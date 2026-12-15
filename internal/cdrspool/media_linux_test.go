//go:build linux

package cdrspool

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func mediaAttemptFixture() string {
	return "m1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
		"|2|1800000000|42|" + strings.Repeat("e", 64) + "|br2|0|0|0|-|-|-|8|1376|0|1|8|0"
}

func TestMediaAttemptJournalKeepsMissingAndZeroDistinct(t *testing.T) {
	row := mediaAttemptFixture()
	event, err := parseRoutingLine([]byte(row), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	var facts mediatrace.Attempt
	if err := json.Unmarshal(event.CDR, &facts); err != nil {
		t.Fatal(err)
	}
	if event.Kind != mediatrace.AttemptKind || event.Leg != eviEgressLeg || event.Attempt != 2 ||
		event.Identity != (Identity{Node: "fixture-node", Boot: strings.Repeat("b", 32), Call: strings.Repeat("a", 64), Sequence: (1 << 36) + 2}) ||
		facts.Number != 2 || facts.ObservedUS != 1800000000000042 || facts.Branch != "br2" ||
		facts.NGSessionSHA256 != strings.Repeat("e", 64) ||
		facts.Ingress.RTP == nil || *facts.Ingress.RTP != (mediatrace.Counters{}) || facts.Ingress.RTCP != nil ||
		facts.Egress.RTP == nil || *facts.Egress.RTP != (mediatrace.Counters{Packets: 8, Bytes: 1376}) ||
		facts.Egress.RTCP == nil || *facts.Egress.RTCP != (mediatrace.Counters{Packets: 1, Bytes: 8}) {
		t.Fatalf("unexpected media event: %+v, %+v", event, facts)
	}
	if _, err := parseJournalLine([]byte(row), "fixture-node"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("commercial journal accepted the media event: %v", err)
	}
	withoutBranch, err := parseRoutingLine([]byte(strings.Replace(row, "|br2|", "|-|", 1)), "fixture-node")
	if err != nil || strings.Contains(string(withoutBranch.CDR), "ng_branch") {
		t.Fatalf("unexpected optional branch: %s, %v", withoutBranch.CDR, err)
	}
}

func TestMediaAttemptJournalRejectsInvalidFacts(t *testing.T) {
	row := mediaAttemptFixture()
	for _, fixture := range []struct {
		name, original, replacement string
	}{
		{"unknown version", "m1|", "m2|"},
		{"different node", "fixture-node", "other-node"},
		{"bad generation", strings.Repeat("b", 32), strings.Repeat("b", 31)},
		{"bad call", strings.Repeat("a", 64), strings.Repeat("a", 65)},
		{"bad digest", strings.Repeat("e", 64), strings.Repeat("E", 64)},
		{"zero attempt", "|2|1800000000", "|0|1800000000"},
		{"attempt overflow", "|2|1800000000", "|4294967296|1800000000"},
		{"timestamp overflow", "|1800000000|", "|253402300800|"},
		{"microseconds overflow", "|42|", "|1000000|"},
		{"unsafe branch", "|br2|", "|br/<2>|"},
		{"long branch", "|br2|", "|" + strings.Repeat("x", 65) + "|"},
		{"empty branch", "|br2|", "||"},
		{"partial stream", "|8|1376|0", "|8|-|0"},
		{"negative counter", "|8|1376|0", "|8|1376|-1"},
		{"counter overflow", "|8|1376|0", "|8|9223372036854775808|0"},
		{"no measured streams", "|br2|0|0|0|-|-|-|8|1376|0|1|8|0", "|br2|-|-|-|-|-|-|-|-|-|-|-|-"},
		{"extra field", "|1|8|0", "|1|8|0|extra"},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			malformed := strings.Replace(row, fixture.original, fixture.replacement, 1)
			if _, err := parseRoutingLine([]byte(malformed), "fixture-node"); !errors.Is(err, ErrInvalid) {
				t.Fatalf("parseRoutingLine error = %v", err)
			}
		})
	}
	maximum := strings.Replace(row, "|8|1376|0", "|8|9223372036854775807|0", 1)
	if _, err := parseRoutingLine([]byte(maximum), "fixture-node"); err != nil {
		t.Fatalf("maximum signed bigint rejected: %v", err)
	}
}

func TestMediaAttemptSinkRejectsCorruptQueuedFacts(t *testing.T) {
	event, err := parseRoutingLine([]byte(mediaAttemptFixture()), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	for _, malformed := range []string{
		strings.Replace(string(event.CDR), `"bytes":0,`, "", 1),
		strings.Replace(string(event.CDR), `"bytes":0,`, `"bytes":0,"unexpected":1,`, 1),
	} {
		event.CDR = []byte(malformed)
		if err := RoutingSink(nil, "luminor")(t.Context(), event); !errors.Is(err, ErrInvalid) {
			t.Fatalf("RoutingSink error = %v", err)
		}
	}
}

func TestPostgresMediaAttemptReplaysTheFirstObservation(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	table := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+table+" (node text, boot text, logical_call text, attempt bigint, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,logical_call,attempt))"); err != nil {
		t.Fatal(err)
	}
	spool := openExample(t, exampleDir(t), Limits{Events: 2, Bytes: 8192})

	sink := RoutingSink(pool, schema)
	deliver := func(row string) error {
		t.Helper()
		event, err := parseRoutingLine([]byte(row), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := spool.Put(event); err != nil {
			t.Fatal(err)
		}
		return spool.Replay(ctx, sink)
	}
	row := mediaAttemptFixture()
	for range 2 {
		if err := deliver(row); err != nil {
			t.Fatal(err)
		}
	}
	conflict := strings.Replace(row, "|8|1376|0", "|9|1548|0", 1)
	if err := deliver(conflict); !errors.Is(err, ErrConflict) {
		t.Fatalf("divergent replay error = %v", err)
	}
	usage, err := spool.Usage()
	if err != nil || usage.PendingEvents != 1 {
		t.Fatalf("rejected event lost: %+v, %v", usage, err)
	}
	var count, packets int64
	var rtpZero, rtcpAbsent bool
	if err := pool.QueryRow(ctx, "SELECT count(*), max((facts#>>'{egress,rtp,packets}')::bigint), "+
		"bool_and(facts#>>'{ingress,rtp,packets}'='0'), bool_and(NOT (facts->'ingress' ? 'rtcp')) FROM "+table).
		Scan(&count, &packets, &rtpZero, &rtcpAbsent); err != nil || count != 1 || packets != 8 || !rtpZero || !rtcpAbsent {
		t.Fatalf("unexpected projection: %d rows, %d packets, zero=%v, absent=%v, %v",
			count, packets, rtpZero, rtcpAbsent, err)
	}
}
