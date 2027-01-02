package main

import (
	"context"
	"encoding/json"
	"maps"
	"net/http"
	"slices"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipoptions"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

type overviewTrunk struct {
	Name          string   `json:"name"`
	ProbeRevision int64    `json:"probe_revision,omitempty"`
	Status        string   `json:"status"`
	Sessions      *int     `json:"sessions,omitempty"`
	ASR           *float64 `json:"asr,omitempty"`
}

const overviewInventoryPages = 32

// Call-ID differs between the legs of a B2BUA. Use it only to compare the
// observations on repeated scans, and group logical calls by the engine key.
type overviewLegIdentity struct {
	key, callID, direction, fromTag, toTag, state string
}

func scanOverviewInventory(ctx context.Context, client *http.Client) (map[overviewLegIdentity]int, bool, bool) {
	q := sipsessions.Query{Limit: sipsessions.MaxLimit}
	observations := make(map[overviewLegIdentity]int)
	cursors := make(map[string]struct{})
	for n := 0; n < overviewInventoryPages; n++ {
		var page sipsessions.Page
		status, err := agentRequestWithLimit(ctx, client, sipsessions.AgentPath+"?"+q.Encode(), &page, sipsessions.MaxPageBytes)
		if err != nil || status != http.StatusOK || !page.ValidFor(q) {
			return nil, n > 0, false
		}
		for _, leg := range page.Legs {
			id := overviewLegIdentity{leg.CallKey, leg.CallID, leg.Direction, leg.FromTag, leg.ToTag, leg.State}
			observations[id]++
		}
		if page.NextCursor == "" {
			return observations, n > 0, true
		}
		if _, seen := cursors[page.NextCursor]; seen {
			return nil, true, false
		}
		cursors[page.NextCursor] = struct{}{}
		q.Cursor = page.NextCursor
	}
	return nil, true, false
}

func readOverviewActiveCalls(ctx context.Context, client *http.Client) (*int, bool) {
	if client == nil {
		return nil, false
	}
	observations, paginated, complete := scanOverviewInventory(ctx, client)
	if !complete {
		return nil, paginated
	}
	// Inventory v1 bounds each read and can invalidate a cursor on mutation.
	// It has no global snapshot token. Require agreement across complete
	// traversals before using a paginated sample.
	if paginated {
		second, _, complete := scanOverviewInventory(ctx, client)
		if !complete || !maps.Equal(observations, second) {
			return nil, true
		}
	}
	calls := make(map[string]bool)
	uncertain := make(map[string]struct{})
	for leg := range observations {
		switch leg.state {
		case "early", "confirmed":
			calls[leg.key] = true
		case "unknown":
			uncertain[leg.key] = struct{}{}
		}
	}
	for key := range uncertain {
		if !calls[key] {
			return nil, true
		}
	}
	total := len(calls)
	return &total, true
}

func collectOverviewCalls(ctx context.Context, client *http.Client, store auth.Store, now time.Time) (*int, []overviewTrunk, bool) {
	type inventorySample struct {
		active    *int
		reachable bool
	}
	parts := make(chan inventorySample, 1)
	go func() {
		inventory, cancel := context.WithTimeout(ctx, time.Second)
		defer cancel()
		active, reachable := readOverviewActiveCalls(inventory, client)
		parts <- inventorySample{active: active, reachable: reachable}
	}()
	trunks := readOverviewTrunks(ctx, store, now)
	sample := <-parts
	active := sample.active
	// Inventory v1 exposes a route name and a sanitized Request-URI, neither
	// of which identifies the selected trunk across retries or shared peers.
	if active != nil && *active == 0 {
		for index := range trunks {
			trunks[index].Sessions = active
		}
	}
	return active, trunks, sample.reachable
}

type deployedProbeProfile struct {
	revisionID, operationID int64
	digest, operationStatus string
	profile                 []byte
}

func readDeployedProbeProfile(ctx context.Context, store auth.Store) (deployedProbeProfile, error) {
	var sample deployedProbeProfile
	// A pending deployment has not started applying. During application or
	// recovery the last completed revision may not describe the live engine.
	err := store.Pool.QueryRow(ctx, `
		SELECT revision.id, revision.profile_sha256, revision.profile, latest.id, latest.status
		FROM luminor.configuration_revisions AS revision
		CROSS JOIN (
			SELECT id, status FROM luminor.configuration_deployments ORDER BY id DESC LIMIT 1
		) AS latest
		WHERE revision.id = (
			SELECT revision_id FROM luminor.configuration_deployments
			WHERE status = 'applied' ORDER BY id DESC LIMIT 1
		) AND NOT EXISTS (
			SELECT FROM luminor.configuration_deployments WHERE status IN ('applying','recovery_required')
		)`).Scan(&sample.revisionID, &sample.digest, &sample.profile, &sample.operationID, &sample.operationStatus)
	return sample, err
}

func probeDeploymentUnchanged(ctx context.Context, store auth.Store, sample deployedProbeProfile) bool {
	var unchanged bool
	err := store.Pool.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT FROM (SELECT id, status FROM luminor.configuration_deployments ORDER BY id DESC LIMIT 1) latest
			WHERE latest.id = $1 AND latest.status = $2
		) AND NOT EXISTS (
			SELECT FROM luminor.configuration_deployments WHERE status IN ('applying','recovery_required')
		)`, sample.operationID, sample.operationStatus).Scan(&unchanged)
	return err == nil && unchanged
}

func readOverviewTrunks(ctx context.Context, store auth.Store, now time.Time) []overviewTrunk {
	if store.Pool == nil {
		return nil
	}
	ctx, cancel := context.WithTimeout(ctx, time.Second)
	defer cancel()
	sample, err := readDeployedProbeProfile(ctx, store)
	// Revision profiles are stored as raw bytea. Decode only the fields
	// needed by the overview and keep the remaining profile out of the API.
	var profile struct {
		Trunks []struct {
			ID string `json:"id"`
		} `json:"trunks"`
		Probes struct {
			ReportState bool     `json:"report_state"`
			Trunks      []string `json:"trunks"`
		} `json:"trunk_probes"`
	}
	if err != nil || json.Unmarshal(sample.profile, &profile) != nil || profile.Trunks == nil {
		return nil
	}
	var observations map[string]string
	if profile.Probes.ReportState && len(profile.Probes.Trunks) > 0 {
		observations, _ = sipoptions.ReadTrunkProbes(ctx)
		if len(observations) != 0 {
			// Discard a sample if a publication crossed the wire exchange,
			// including a failed attempt that restored the previous revision.
			if !probeDeploymentUnchanged(ctx, store, sample) {
				observations = nil
			}
		}
	}
	trunks := make([]overviewTrunk, 0, len(profile.Trunks))
	for _, trunk := range profile.Trunks {
		row := overviewTrunk{Name: trunk.ID, Status: "unknown"}
		if slices.Contains(profile.Probes.Trunks, trunk.ID) {
			switch observations[trunk.ID] {
			case "up":
				row.Status, row.ProbeRevision = "active", sample.revisionID
			case "down":
				row.Status, row.ProbeRevision = "unavailable", sample.revisionID
			case "pending":
				row.Status, row.ProbeRevision = "pending", sample.revisionID
			}
		}
		trunks = append(trunks, row)
	}
	loadOverviewASR(ctx, store, now, sample.digest, trunks)
	return trunks
}

// The indexed CDR logical start bounds the last-hour cohort. A finalized
// egress INVITE is eligible once, by (node, boot, logical_call, attempt). An
// ingress seizure is eligible only when its first routing fact identifies the
// trunk and the logical CDR contains an answer or a terminal outcome.
func loadOverviewASR(ctx context.Context, store auth.Store, now time.Time, digest string, trunks []overviewTrunk) {
	if len(trunks) == 0 {
		return
	}
	rows, err := store.Pool.Query(ctx, `
		WITH attempts AS MATERIALIZED (
			SELECT r.node,r.boot,r.logical_call,r.attempt,r.facts
			FROM luminor.cdr_milestone AS start
			JOIN luminor.call_routing_attempt AS r USING (node,boot,logical_call)
			WHERE start.leg='' AND start.attempt=0 AND start.phase='cdr.started'
			  AND COALESCE(start.search_started_us,start.observed_us) >= $1
			  AND COALESCE(start.search_started_us,start.observed_us) < $2
			  AND r.observed_us >= $1 AND r.observed_us < $2
			  AND r.facts->>'profile_sha256'=$3
			  AND r.facts->'attempt'=to_jsonb(r.attempt)
			  AND r.facts->'observed_us'=to_jsonb(r.observed_us)
		), seizures AS (
			SELECT a.facts->>'egress_trunk' AS trunk, m.sip_response < 300 AS answered
			FROM attempts AS a JOIN luminor.cdr_milestone AS m USING (node,boot,logical_call,attempt)
			WHERE m.leg='egress' AND m.phase='cdr.ended' AND m.sip_response BETWEEN 200 AND 699
			  AND m.observed_us < $2
			UNION ALL
			SELECT a.facts->>'ingress' AS trunk, bool_or(m.sip_response < 300) AS answered
			FROM attempts AS a JOIN luminor.cdr_milestone AS m USING (node,boot,logical_call)
			WHERE a.attempt=1 AND m.leg='' AND m.attempt=0
			  AND m.phase IN ('cdr.answered','cdr.ended') AND m.sip_response BETWEEN 200 AND 699
			  AND m.observed_us < $2
			GROUP BY a.node,a.boot,a.logical_call,a.facts->>'ingress'
		)
		SELECT trunk,count(*),count(*) FILTER (WHERE answered)
		FROM seizures WHERE trunk IS NOT NULL AND trunk <> '' GROUP BY trunk`,
		now.Add(-time.Hour).UnixMicro(), now.UnixMicro(), digest)
	if err != nil {
		return
	}
	defer rows.Close()
	rates := make(map[string]float64, len(trunks))
	for rows.Next() {
		var trunk string
		var eligible, answered int64
		if rows.Scan(&trunk, &eligible, &answered) != nil || eligible == 0 {
			return
		}
		rates[trunk] = 100 * float64(answered) / float64(eligible)
	}
	if rows.Err() != nil {
		return
	}
	for index := range trunks {
		if rate, found := rates[trunks[index].Name]; found {
			trunks[index].ASR = &rate
		}
	}
}
