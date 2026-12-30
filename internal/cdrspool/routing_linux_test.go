//go:build linux

package cdrspool

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

func TestPostgresRoutingSinkKeepsTheFirstObservation(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	table := pgx.Identifier{schema, "call_routing_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+table+" (node text, boot text, logical_call text, attempt bigint, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,logical_call,attempt))"); err != nil {
		t.Fatal(err)
	}
	row := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1|1800000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0"
	withHost := func(host string) Event {
		t.Helper()
		event, err := parseRoutingAttemptLine([]byte(strings.Replace(row, "192.0.2.25", host, 1)), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		return event
	}
	sink := RoutingSink(pool, schema)
	for range 2 {
		if err := sink(ctx, withHost("192.0.2.25")); err != nil {
			t.Fatal(err)
		}
	}
	if err := sink(ctx, withHost("192.0.2.26")); !errors.Is(err, ErrConflict) {
		t.Fatalf("divergent replay error = %v", err)
	}
	var host string
	if err := pool.QueryRow(ctx, "SELECT facts->>'next_hop_host' FROM "+table).Scan(&host); err != nil || host != "192.0.2.25" {
		t.Fatalf("first observation = %q, error = %v", host, err)
	}
}

func TestRoutingJournalUsesBoundedIndependentIdentity(t *testing.T) {
	valid := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|2|1800000000|42|pbx|legacy-1|operators|least_cost|2001:db8::25|5061|voice|luminor_optimized|503"
	event, err := parseRoutingAttemptLine([]byte(valid), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	var facts routingtrace.Attempt
	if err := json.Unmarshal(event.CDR, &facts); err != nil || event.Kind != routingtrace.AttemptKind ||
		event.Identity.Sequence != routingSequence(2) || facts.Host != "2001:db8::25" ||
		facts.ObservedUS != 1800000000000042 || facts.RetryCode != 503 {
		t.Fatalf("unexpected observed attempt: %+v, %+v (%v)", event, facts, err)
	}
	if _, err := parseJournalLine([]byte(valid), "fixture-node"); err == nil {
		t.Fatal("commercial journal cannot consume routing rows")
	}
	for _, raw := range []string{
		strings.Replace(valid, "fixture-node", "another-node", 1),
		strings.Replace(valid, "|2|1800000000", "|1|1800000000", 1),
		strings.Replace(valid, "2001:db8::25", "user@example.net", 1),
		strings.Replace(valid, "|operators|", "|operators|injected|", 1),
		valid + "|extra",
	} {
		if _, err := parseRoutingAttemptLine([]byte(raw), "fixture-node"); err == nil {
			t.Fatal("accepted an invalid routing row")
		}
	}
}

func TestRoutingJournalR2PreservesIdentityAndHistoricalBytes(t *testing.T) {
	r1 := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|2|1800000000|42|pbx|legacy-1|operators|least_cost|2001:db8::25|5061|voice|luminor_optimized|503"
	digest := strings.Repeat("ab", 32)
	r2 := "r2" + r1[2:] + "|operator-2|" + digest
	old, err := parseRoutingLine([]byte(r1), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	wantHistorical := `{"attempt":2,"observed_us":1800000000000042,"ingress":"pbx","route":"legacy-1","group":"operators","strategy":"least_cost","next_hop_host":"2001:db8::25","next_hop_port":5061,"media_profile":"voice","requested_media_engine":"luminor_optimized","retry_sip_code":503}`
	if string(old.CDR) != wantHistorical {
		t.Fatalf("r1 facts changed: %s", old.CDR)
	}
	current, err := parseRoutingLine([]byte(r2), "fixture-node")
	if err != nil || old.Identity != current.Identity || old.Attempt != current.Attempt || old.Kind != current.Kind || old.Leg != current.Leg {
		t.Fatalf("r2 changed routing identity (%v)", err)
	}
	var facts routingtrace.Attempt
	if err := json.Unmarshal(current.CDR, &facts); err != nil || facts.EgressTrunk != "operator-2" || facts.ProfileSHA256 != digest {
		t.Fatalf("r2 provenance was not retained (%v)", err)
	}
	facts.EgressTrunk, facts.ProfileSHA256 = "", ""
	if data, err := json.Marshal(facts); err != nil || string(data) != wantHistorical {
		t.Fatalf("r2 changed existing facts: %s (%v)", data, err)
	}
	unknown, err := parseRoutingLine([]byte(strings.Replace(r2, "|operator-2|", "|-|", 1)), "fixture-node")
	if err != nil || json.Unmarshal(unknown.CDR, &facts) != nil || facts.EgressTrunk != "" || facts.ProfileSHA256 != digest || strings.Contains(string(unknown.CDR), `"egress_trunk"`) {
		t.Fatalf("r2 missing trunk was not represented by absence (%v)", err)
	}
	for _, invalid := range []string{
		"r2" + r1[2:], r1 + "|operator-2|" + digest,
		strings.Replace(r2, "|operator-2|", "||", 1),
		strings.Replace(r2, "|operator-2|", "|user@example.net|", 1),
		strings.Replace(r2, "|operator-2|", "|"+strings.Repeat("a", 65)+"|", 1),
		strings.Replace(r2, digest, "-", 1), strings.Replace(r2, digest, "", 1),
		strings.Replace(r2, digest, strings.ToUpper(digest), 1), strings.Replace(r2, digest, digest[:63], 1),
		r2 + "|extra",
	} {
		if _, err := parseRoutingLine([]byte(invalid), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid r2 accepted (%v)", err)
		}
	}
	// A malformed retained DTO must also be rejected by the sink before SQL.
	current.CDR = []byte(wantHistorical[:len(wantHistorical)-1] + `,"egress_trunk":"operator-2"}`)
	if err := RoutingSink(nil, "luminor")(t.Context(), current); !errors.Is(err, ErrInvalid) {
		t.Fatalf("invalid retained r2 error = %v", err)
	}
}

func TestRoutingJournalR3DecodesOnlyObservedFirstAttempt(t *testing.T) {
	r2 := "r2|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1|1800000000|42|pbx|route-1|operators|priority|192.0.2.25|5061|voice|standard|0|operator-2|" +
		strings.Repeat("ab", 32)
	r3 := "r3" + r2[2:] + "|operator-1:probe_ineligible,operator-3:number_policy|rate:trunk,session:standard_engine"
	old, err := parseRoutingLine([]byte(r2), "fixture-node")
	if err != nil || strings.Contains(string(old.CDR), `"evaluation"`) {
		t.Fatalf("legacy observation changed: %v", err)
	}
	event, err := parseRoutingLine([]byte(r3), "fixture-node")
	if err != nil || event.Identity != old.Identity || event.Attempt != 1 || event.Kind != old.Kind {
		t.Fatalf("r3 changed the attempt identity: %v", err)
	}
	var facts routingtrace.Attempt
	if err := json.Unmarshal(event.CDR, &facts); err != nil || facts.Evaluation == nil ||
		!strings.Contains(string(event.CDR), `"excluded_candidates":[{"trunk":"operator-1","reason":"probe_ineligible"},{"trunk":"operator-3","reason":"number_policy"}]`) ||
		!strings.Contains(string(event.CDR), `"passed_admission_checks":[{"policy":"rate","scope":"trunk"},{"policy":"session","scope":"standard_engine"}]`) {
		t.Fatalf("unexpected evaluation: %s (%v)", event.CDR, err)
	}
	wire, err := parseRoutingLine([]byte(strings.ReplaceAll(r3, ",", " ")), "fixture-node")
	if err != nil || wire.Identity != event.Identity || string(wire.CDR) != string(event.CDR) {
		t.Fatalf("wire evaluation differs from prototype: %s (%v)", wire.CDR, err)
	}
	empty, err := parseRoutingLine([]byte("r3"+r2[2:]+"|-|-"), "fixture-node")
	if err != nil || !strings.Contains(string(empty.CDR), `"evaluation":{"excluded_candidates":[],"passed_admission_checks":[]}`) {
		t.Fatalf("observed empty evaluation was lost: %s (%v)", empty.CDR, err)
	}
	for _, raw := range []string{
		"r3" + r2[2:], r3 + "|extra",
		strings.Replace(r3, "|1|1800000000", "|2|1800000000", 1),
		strings.Replace(r3, "|operator-2|", "|-|", 1),
		strings.Replace(r3, "|operators|priority|", "|-|direct|", 1),
		strings.Replace(r3, "|priority|", "|weighted|", 1),
		strings.Replace(r3, "operator-1:probe_ineligible", "operator-2:probe_ineligible", 1),
		strings.Replace(r3, "operator-1:probe_ineligible", "operator-3:probe_ineligible", 1),
		strings.Replace(r3, "operator-1:probe_ineligible", "operator-1:guessed_from_config", 1),
		strings.Replace(r3, "rate:trunk", "rate:trunk,rate:trunk", 1),
		strings.Replace(r3, "session:standard_engine", "session:standard_engine,session:luminor_optimized_engine", 1),
		strings.Replace(r3, "session:standard_engine", "session:luminor_optimized_engine", 1),
		strings.Replace(r3, "|voice|standard|", "|voice|-|", 1),
		strings.Replace(r3, "rate:trunk", "rate:ip_group", 1),
		"r3" + r2[2:] + "||-",
		"r3" + r2[2:] + "|-|" + strings.Repeat("rate:trunk,", 4096),
	} {
		if _, err := parseRoutingLine([]byte(raw), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid r3 accepted (%v)", err)
		}
	}
}

func TestRoutingJournalR4PreservesInheritedFacts(t *testing.T) {
	r1 := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1|1800000000|42|pbx|route-1|operators|priority|192.0.2.25|5061|voice|standard|0"
	r2 := "r2" + r1[2:] + "|operator-2|" + strings.Repeat("ab", 32)
	r3 := "r3" + r2[2:] + "|operator-1:probe_ineligible|session:standard_engine"
	for _, legacy := range []string{r1, r2, r3} {
		old, err := parseRoutingLine([]byte(legacy), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		for _, relay := range []string{"standard", "w2"} {
			event, err := parseRoutingLine([]byte("r4|"+legacy+"|"+relay), "fixture-node")
			if err != nil || event.Identity != old.Identity || event.Attempt != old.Attempt || event.Kind != old.Kind {
				t.Fatalf("r4 changed routing identity (%v)", err)
			}
			var facts routingtrace.Attempt
			if err := json.Unmarshal(event.CDR, &facts); err != nil || facts.MediaRelayMode != relay {
				t.Fatalf("missing r4 relay mode: %s (%v)", event.CDR, err)
			}
			facts.MediaRelayMode = ""
			encoded, err := json.Marshal(facts)
			if err != nil || string(encoded) != string(old.CDR) {
				t.Fatalf("r4 changed inherited routing facts: %s (%v)", encoded, err)
			}
		}
	}
	for _, row := range []string{"r4|" + r1, "r4|" + r1 + "|", "r4|" + r1 + "|rc2", "r4|r4|" + r1 + "|w2"} {
		if _, err := parseRoutingLine([]byte(row), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid r4 row accepted (%v)", err)
		}
	}
}

func TestPostgresRoutingJournalReplayAndLegacyConflict(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	table := pgx.Identifier{schema, "call_routing_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+table+" (node text, boot text, logical_call text, attempt bigint, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,logical_call,attempt))"); err != nil {
		t.Fatal(err)
	}
	r1 := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1|1800000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0"
	digest := strings.Repeat("ab", 32)
	r2 := "r2" + r1[2:] + "|operator-2|" + digest
	sink := RoutingSink(pool, schema)
	deliver := func(row string) error {
		t.Helper()
		event, err := parseRoutingLine([]byte(row), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		return sink(ctx, event)
	}
	if err := deliver(r1); err != nil {
		t.Fatal(err)
	}
	if err := deliver(r2); !errors.Is(err, ErrConflict) {
		t.Fatalf("r2 reclassified a retained r1 observation: %v", err)
	}
	var changed bool
	if err := pool.QueryRow(ctx, "SELECT facts ? 'profile_sha256' OR facts ? 'egress_trunk' FROM "+table).Scan(&changed); err != nil || changed {
		t.Fatalf("legacy observation changed: %v (%v)", changed, err)
	}
	// Deliver r2 first under a separate identity and verify immutable replay.
	firstR2 := strings.Replace(r2, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	legacyR2ID := strings.Replace(r1, strings.Repeat("a", 64), strings.Repeat("c", 64), 1)
	for range 2 {
		if err := deliver(firstR2); err != nil {
			t.Fatal(err)
		}
	}
	for _, conflicting := range []string{
		legacyR2ID, strings.Replace(firstR2, digest, strings.Repeat("cd", 32), 1),
		strings.Replace(firstR2, "|operator-2|", "|operator-3|", 1),
	} {
		if err := deliver(conflicting); !errors.Is(err, ErrConflict) {
			t.Fatalf("divergent r2 replay error = %v", err)
		}
	}
	var count int
	var trunk, hash string
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&count); err != nil || count != 2 {
		t.Fatalf("routing rows = %d (%v)", count, err)
	}
	if err := pool.QueryRow(ctx, "SELECT facts->>'egress_trunk',facts->>'profile_sha256' FROM "+table+" WHERE logical_call=$1", strings.Repeat("c", 64)).Scan(&trunk, &hash); err != nil || trunk != "operator-2" || hash != digest {
		t.Fatalf("r2 retained facts changed: %q/%q (%v)", trunk, hash, err)
	}

	r2SameAttempt := strings.Replace(r2, strings.Repeat("a", 64), strings.Repeat("d", 64), 1)
	r2SameAttempt = strings.Replace(r2SameAttempt, "|5061|-|-|0", "|5061|-|standard|0", 1)
	r3 := "r3" + r2SameAttempt[2:] + "|-|session:standard_engine"
	for range 2 {
		if err := deliver(r3); err != nil {
			t.Fatal(err)
		}
	}
	for _, conflicting := range []string{r2SameAttempt, r3 + ",rate:global"} {
		if err := deliver(conflicting); !errors.Is(err, ErrConflict) {
			t.Fatalf("divergent r3 replay error = %v", err)
		}
	}
	var policy, scope string
	if err := pool.QueryRow(ctx, "SELECT facts#>>'{evaluation,passed_admission_checks,0,policy}',"+
		"facts#>>'{evaluation,passed_admission_checks,0,scope}' FROM "+table+" WHERE logical_call=$1",
		strings.Repeat("d", 64)).Scan(&policy, &scope); err != nil || policy != "session" || scope != "standard_engine" {
		t.Fatalf("r3 retained facts changed: %q/%q (%v)", policy, scope, err)
	}
}

func TestRoutingAdmissionKeepsTMIdentitySeparateFromEgress(t *testing.T) {
	line := "a1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1800000000|42|pbx|legacy-1|operators|session|route_group|quota_exhausted|503"
	event, err := parseRoutingLine([]byte(line), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	var facts routingtrace.Admission
	if err := json.Unmarshal(event.CDR, &facts); err != nil || event.Kind != routingtrace.AdmissionKind ||
		event.Attempt != 0 || event.Leg != "" || event.Identity.Sequence == routingSequence(1) ||
		event.Identity.Call != strings.Repeat("a", 64) || facts.Cause != "quota_exhausted" {
		t.Fatalf("unexpected admission: %+v %+v (%v)", event, facts, err)
	}
	for _, raw := range []string{
		strings.Replace(line, "|operators|", "|-|", 1),
		strings.Replace(line, "|session|", "|rate|", 1),
		strings.Replace(line, "|503", "|200", 1),
		strings.Replace(line, "|42|", "|1000000|", 1),
	} {
		if _, err := parseRoutingLine([]byte(raw), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatal("accepted an invalid admission row")
		}
	}
	if _, err := parseJournalLine([]byte(line), "fixture-node"); err == nil {
		t.Fatal("commercial journal accepted an admission row")
	}
}

func TestUnmatchedOccurrencesHaveIndependentDurableRecords(t *testing.T) {
	row := "a2|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1800000000|42|pbx|-|-|routing|destination|no_matching_route|404"
	first, err := parseRoutingLine([]byte(row), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	second, err := parseRoutingLine([]byte(strings.Replace(row, "|42|", "|43|", 1)), "fixture-node")
	if err != nil || first.Identity.Call != second.Identity.Call || first.Identity.Sequence == second.Identity.Sequence ||
		first.Attempt != 0 || first.Leg != "" {
		t.Fatalf("unexpected unmatched occurrences: %+v %+v (%v)", first.Identity, second.Identity, err)
	}
	for _, invalid := range []string{
		strings.Replace(row, "a2|", "a1|", 1),
		strings.Replace(row, "|pbx|-|", "|pbx|legacy-1|", 1),
		strings.Replace(row, "|404", "|503", 1),
	} {
		if _, err := parseRoutingLine([]byte(invalid), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatal("accepted invalid unmatched decision")
		}
	}
}

func TestPostgresStatelessAdmissionKeepsFirstDeliveredObservation(t *testing.T) {
	for _, fixture := range []struct {
		version string
		facts   string
	}{
		{"a2", "pbx|-|-|routing|destination|no_matching_route|404"},
		{"a3", "pbx|legacy-1|operators|routing|route_group|no_healthy_trunk|503"},
	} {
		t.Run(fixture.version, func(t *testing.T) {
			assertPostgresStatelessAdmission(t, fixture.version, fixture.facts)
		})
	}
}

func assertPostgresStatelessAdmission(t *testing.T, version, facts string) {
	t.Helper()
	ctx, pool, schema := postgresExample(t)
	table := pgx.Identifier{schema, "routing_admission"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+table+" (node text, boot text, transaction_digest text, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,transaction_digest))"); err != nil {
		t.Fatal(err)
	}
	row := version + "|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1800000000|43|" + facts
	sink := RoutingSink(pool, schema)
	deliver := func(raw string) error {
		t.Helper()
		event, err := parseRoutingLine([]byte(raw), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		return sink(ctx, event)
	}
	if err := deliver(row); err != nil {
		t.Fatal(err)
	}
	if err := deliver(strings.Replace(row, "|43|", "|42|", 1)); err != nil {
		t.Fatal(err)
	}
	if err := deliver(strings.Replace(row, "|pbx|", "|other|", 1)); !errors.Is(err, ErrConflict) {
		t.Fatalf("divergent facts error = %v", err)
	}
	var observed int64
	var ingress string
	if err := pool.QueryRow(ctx, "SELECT observed_us,facts->>'ingress' FROM "+table).Scan(&observed, &ingress); err != nil ||
		observed != 1800000000000043 || ingress != "pbx" {
		t.Fatalf("retained observation: %d/%q (%v)", observed, ingress, err)
	}
}

func TestAvailabilityAdmissionRequiresExactVersionAndRouteGroup(t *testing.T) {
	row := "a3|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|1800000000|42|pbx|legacy-1|operators|routing|route_group|no_healthy_trunk|503"
	event, err := parseRoutingLine([]byte(row), "fixture-node")
	var facts routingtrace.Admission
	if err != nil || json.Unmarshal(event.CDR, &facts) != nil || facts.Route != "legacy-1" ||
		facts.Group != "operators" || event.Identity.Sequence != (1<<40)+1800000000000042 {
		t.Fatalf("unexpected availability admission: %+v %+v (%v)", event, facts, err)
	}
	for _, invalid := range []string{
		strings.Replace(row, "a3|", "a2|", 1),
		strings.Replace(row, "a3|", "a1|", 1),
		strings.Replace(row, "a3|", "a4|", 1),
		strings.Replace(row, "|legacy-1|", "|-|", 1),
		strings.Replace(row, "|operators|", "|-|", 1),
		strings.Replace(row, "|route_group|", "|destination|", 1),
		strings.Replace(row, "|503", "|404", 1),
	} {
		if _, err := parseRoutingLine([]byte(invalid), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("accepted invalid availability admission: %s", invalid)
		}
	}
}
