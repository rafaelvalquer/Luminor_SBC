//go:build linux

package cdrspool

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

var ErrRTCPParentUnverified = errors.New("RTCP observation has no matching terminal evidence")

// RTCPObservationSink persists a normalized observation only after it resolves
// against a verified media interval and its final media attempt exists. Native
// HEP v3 also requires a successful CDR outcome for that SIP attempt.
// The caller authenticates the producer and supplies the complete candidate set.
func RTCPObservationSink(pool *pgxpool.Pool, schema string) rtcpObservationStore {
	write := func(ctx context.Context, insert, compare string, args ...any) error {
		return persistRoutingFact(ctx, pool, insert, compare, args...)
	}
	project := rtcpObservationProjector(schema, false)
	return func(ctx context.Context, observation mediatrace.RTCPObservation, intervals []mediatrace.RTCPAttemptInterval) error {
		return project(ctx, observation, intervals, write)
	}
}

type rtcpFactWriter func(context.Context, string, string, ...any) error

func rtcpObservationProjector(schema string, requireW2 bool) func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval, rtcpFactWriter) error {
	attempt := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	history := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	const key = "(node,boot,logical_call,attempt)"
	const parentMatch = " p WHERE (p.node,p.boot,p.logical_call,p.attempt)=($1,$2,$3,$4)" +
		" AND p.observed_us >= $7 AND p.facts->>'ng_session_sha256' = $11" +
		" AND ($12::text IS NULL OR COALESCE(p.facts->>'ng_branch','') = $12)"
	queries := func(match string) (insert, compare string) {
		insert = "INSERT INTO " + history + " (node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type,facts)" +
			" SELECT $1,$2,$3,$4,$5,$6,$7,$8,$9,$10::jsonb FROM " + attempt + match +
			" ON CONFLICT DO NOTHING"
		compare = "SELECT facts=$10::jsonb FROM " + history +
			" WHERE " + key + "=($1,$2,$3,$4)" +
			" AND (leg,capture_id,observed_us,reporter_ssrc,packet_type)=($5,$6,$7,$8,$9)" +
			" AND EXISTS (SELECT FROM " + attempt + match + ")"
		return insert, compare
	}
	milestones := pgx.Identifier{schema, "cdr_milestone"}.Sanitize()
	const milestoneKey = " WHERE (node,boot,logical_call)=($1,$2,$3)"
	const egressAttempt = "leg='egress' AND attempt=$4"
	// The attempt's final INVITE response may precede every RTCP report.
	// The media fact and interval supply the observation's time bounds.
	sipOutcome := " AND EXISTS (SELECT FROM " + milestones + milestoneKey +
		" AND " + egressAttempt + " AND phase='" + cdrEnded + "' AND sip_response BETWEEN 200 AND 299)" +
		" AND NOT EXISTS (SELECT FROM " + milestones + milestoneKey +
		" AND phase='" + cdrObservationLost + "' AND ((" + egressAttempt + ") OR (leg='' AND attempt=0)))"
	insertLegacy, compareLegacy := queries(parentMatch)
	if requireW2 {
		sipOutcome += " AND NOT " + rtcpWindowConflictPredicate(schema, "$1", "$11")
	}
	insertV3, compareV3 := queries(parentMatch + sipOutcome)
	return func(ctx context.Context, observation mediatrace.RTCPObservation, intervals []mediatrace.RTCPAttemptInterval, write rtcpFactWriter) error {
		if requireW2 && (observation.Path == nil || observation.Path.Epoch <= 0) {
			return ErrInvalid
		}
		ref, err := mediatrace.ResolveRTCPAttempt(observation, intervals)
		if err != nil {
			return err
		}
		if len(observation.Reports) > 31 {
			return ErrInvalid
		}
		for _, report := range observation.Reports {
			if report.CumulativeLoss < -(1<<23) || report.CumulativeLoss >= 1<<23 {
				return ErrInvalid
			}
		}
		var packetType int16 = 201
		if observation.Sender != nil {
			packetType = 200
		}
		leg := "ingress"
		if ref.Leg == mediatrace.RTCPEgress {
			leg = "egress"
		}
		// Keep only numeric report fields. An empty report list has one
		// representation even if a replay caller supplied a nil slice.
		reports := observation.Reports
		if reports == nil {
			reports = []mediatrace.RTCPReport{}
		}
		facts, err := json.Marshal(mediatrace.RTCPObservationFacts{Sender: observation.Sender, Reports: reports})
		if err != nil {
			return err
		}
		insert, compare := insertLegacy, compareLegacy
		var nativeBranch any
		if observation.Path != nil {
			nativeBranch = ref.NGBranch
			if observation.Path.Epoch > 0 {
				insert, compare = insertV3, compareV3
			}
		}
		err = write(ctx, insert, compare,
			ref.Node, hex.EncodeToString(ref.Boot[:]), hex.EncodeToString(ref.LogicalCall[:]),
			int64(ref.Attempt), leg, int64(observation.CaptureID), observation.ObservedUS,
			int64(observation.ReporterSSRC), packetType, facts, hex.EncodeToString(observation.SessionKey[:]), nativeBranch)
		var violation *pgconn.PgError
		if errors.Is(err, pgx.ErrNoRows) || (errors.As(err, &violation) && violation.Code == "23503" &&
			violation.ConstraintName == "call_media_rtcp_observation_attempt_fk") {
			return ErrRTCPParentUnverified
		}
		return err
	}
}
