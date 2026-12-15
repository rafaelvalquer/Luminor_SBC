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
