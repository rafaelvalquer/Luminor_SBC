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

func mediaQualityFixture() string {
	row := strings.Replace(mediaAttemptFixture(), "m1|", "m2|", 1)
	row = strings.Replace(row, "|0|0|0|-|-|-|", "|8|1376|0|2|60|0|", 1)
	return row + "|0|4294967295|2|0|0|41|-|4294967295|0|1|25|9|34|25470"
}

func mediaRefusalFixture() string {
	fields := strings.Split(mediaAttemptFixture(), "|")[:7]
	fields[0] = "mf1"
	return strings.Join(fields, "|") + "|transcoding_quota"
}

func TestMediaRefusalJournal(t *testing.T) {
	row := mediaRefusalFixture()
	event, err := parseRoutingLine([]byte(row), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	legacy, err := parseRoutingLine([]byte(mediaAttemptFixture()), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	if event.Identity != legacy.Identity || event.Kind != legacy.Kind || event.Leg != legacy.Leg ||
		event.Attempt != legacy.Attempt {
		t.Fatalf("refusal does not share the identity of the attempt: %+v", event)
	}
	want := `{"attempt":2,"observed_us":1800000000000042,"ingress":{},"egress":{},"offer_refusal":"transcoding_quota"}`
	if string(event.CDR) != want {
		t.Fatalf("unexpected refusal: %s", event.CDR)
	}
	for _, invalid := range []string{
		strings.Replace(row, "|2|", "|0|", 1),
		strings.Replace(row, "|42|", "|1000000|", 1),
		strings.Replace(row, "transcoding_quota", "session_limit", 1),
		strings.TrimSuffix(row, "transcoding_quota"),
		row + "|0",
	} {
		if _, err := parseRoutingLine([]byte(invalid), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid refusal accepted: %q, %v", invalid, err)
		}
	}
	for _, invalid := range []string{
		strings.Replace(want, `"ingress":{}`, `"ingress":{"rtp":{"packets":0,"bytes":0,"errors":0}}`, 1),
		strings.Replace(want, `"ingress"`, `"ng_session_sha256":"`+strings.Repeat("a", 64)+`","ingress"`, 1),
	} {
		event.CDR = []byte(invalid)
		if err := RoutingSink(nil, "luminor")(t.Context(), event); !errors.Is(err, ErrInvalid) {
			t.Fatalf("contradictory refusal accepted: %v", err)
		}
	}
}

func TestMediaQualityJournal(t *testing.T) {
	row := mediaQualityFixture()
	event, err := parseRoutingLine([]byte(row), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	var facts mediatrace.Attempt
	if err := json.Unmarshal(event.CDR, &facts); err != nil {
		t.Fatal(err)
	}
	wantIngress := mediatrace.RTCPQuality{ReporterSSRC: 0, ReportedSourceSSRC: 4294967295, Samples: 2, MOSTenths: 41}
	wantEgress := mediatrace.RTCPQuality{ReporterSSRC: 4294967295, ReportedSourceSSRC: 0, Samples: 1,
		JitterMS: 25, ReportedLossPercent: 9, MOSTenths: 34, RoundTripLegUS: 25470}
	if facts.Ingress.Quality == nil || *facts.Ingress.Quality != wantIngress ||
		facts.Egress.Quality == nil || *facts.Egress.Quality != wantEgress ||
		strings.Count(string(event.CDR), "round_trip_leg_us") != 1 {
		t.Fatalf("unexpected quality: %s", event.CDR)
	}
	if _, err := parseJournalLine([]byte(row), "fixture-node"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("commercial journal accepted the media event: %v", err)
	}
	// The reporter may receive RTP without sending any RTP of its own.
	oneWay := strings.Replace(row, "|8|1376|0|2|60|0|", "|-|-|-|2|60|0|", 1)
	oneWay = strings.Replace(oneWay, "|4294967295|0|1|25|9|34|25470", "|-|-|-|-|-|-|-", 1)
	if _, err := parseRoutingLine([]byte(oneWay), "fixture-node"); err != nil {
		t.Fatalf("one-way measurement with one reporter rejected: %v", err)
	}
	for _, tc := range []struct {
		name, original, replacement string
	}{
		{"partial quality", "|0|4294967295|2", "|-|4294967295|2"},
		{"no quality", "|0|4294967295|2|0|0|41|-|4294967295|0|1|25|9|34|25470", strings.Repeat("|-", 14)},
		{"zero RTT", "|25|9|34|25470", "|25|9|34|0"},
		{"large RTT", "|25|9|34|25470", "|25|9|34|10000001"},
		{"large loss", "|25|9|34|", "|25|101|34|"},
		{"large jitter", "|25|9|34|", "|4294967296|9|34|"},
		{"zero samples", "|0|4294967295|2|", "|0|4294967295|0|"},
		{"too many samples", "|0|4294967295|2|", "|0|4294967295|3|"},
		{"invalid MOS", "|25|9|34|", "|25|9|9|"},
		{"self report", "|4294967295|0|1|25", "|4294967295|4294967295|1|25"},
		{"mismatched report", "|4294967295|0|1|25", "|4294967295|17|1|25"},
		{"no RTCP", "|8|1376|0|2|60|0|", "|8|1376|0|-|-|-|"},
		{"no peer RTP", "|8|1376|0|1|8|0|", "|-|-|-|1|8|0|"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			invalid := strings.Replace(row, tc.original, tc.replacement, 1)
			if _, err := parseRoutingLine([]byte(invalid), "fixture-node"); !errors.Is(err, ErrInvalid) {
				t.Fatalf("invalid m2 accepted: %v", err)
			}
		})
	}
}

func TestMediaCodecJournal(t *testing.T) {
	withQuality := strings.Replace(mediaQualityFixture(), "m2|", "m3|", 1)
	withoutQuality := strings.Replace(mediaAttemptFixture(), "m1|", "m3|", 1) + strings.Repeat("|-", 14)
	for _, tc := range []struct {
		row, ingress, egress string
		quality              bool
	}{
		{withQuality + "|PCMA/8000|opus/48000/2", "PCMA/8000", "opus/48000/2", true},
		{withoutQuality + "|-|PCMA/8000", "", "PCMA/8000", false},
	} {
		event, err := parseRoutingLine([]byte(tc.row), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		var facts mediatrace.Attempt
		if err := json.Unmarshal(event.CDR, &facts); err != nil ||
			facts.Ingress.ReceivedAudioCodec != tc.ingress || facts.Egress.ReceivedAudioCodec != tc.egress ||
			(facts.Ingress.Quality != nil) != tc.quality || (facts.Egress.Quality != nil) != tc.quality {
			t.Fatalf("unexpected codec observation: %s, %v", event.CDR, err)
		}
	}
	for _, codecs := range []string{"|-|-", "||PCMA/8000", "|PCMA/8000|-", "|-|opus", "|-|opus/0", "|-|x/8000|extra",
		"|-|" + strings.Repeat("x", 28) + "/8000"} {
		if _, err := parseRoutingLine([]byte(withoutQuality+codecs), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid codec observation accepted: %q, %v", codecs, err)
		}
	}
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
		{"short version two", "m1|", "m2|"},
		{"unknown version", "m1|", "m3|"},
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

func TestPostgresMediaQualityKeepsTheFirstFact(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	table := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+table+" (node text, boot text, logical_call text, attempt bigint, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,logical_call,attempt))"); err != nil {
		t.Fatal(err)
	}
	m2 := mediaQualityFixture()
	m1 := strings.Replace(strings.Join(strings.Split(m2, "|")[:mediaFields], "|"), "m2|", "m1|", 1)
	changed := strings.Replace(m2, "|25|9|34|", "|25|10|34|", 1)
	m3 := strings.Replace(m2, "m2|", "m3|", 1) + "|PCMA/8000|opus/48000/2"
	refusal := mediaRefusalFixture()
	for _, order := range []struct {
		call, first, conflict string
		hasQuality            bool
		codec                 string
		refusal               bool
	}{
		{"a", m2, m1, true, "", false}, {"c", m1, m2, false, "", false}, {"d", m2, changed, true, "", false},
		{"e", m3, m2, true, "opus/48000/2", false}, {"f", m2, m3, true, "", false},
		{"9", refusal, m3, false, "", true}, {"b", m3, refusal, true, "opus/48000/2", false},
	} {
		spool := openExample(t, exampleDir(t), Limits{Events: 2, Bytes: 8192})
		deliver := func(row string) error {
			row = strings.Replace(row, strings.Repeat("a", 64), strings.Repeat(order.call, 64), 1)
			event, err := parseRoutingLine([]byte(row), "fixture-node")
			if err != nil {
				t.Fatal(err)
			}
			if err := spool.Put(event); err != nil {
				t.Fatal(err)
			}
			return spool.Replay(ctx, RoutingSink(pool, schema))
		}
		for range 2 {
			if err := deliver(order.first); err != nil {
				t.Fatal(err)
			}
		}
		if err := deliver(order.conflict); !errors.Is(err, ErrConflict) {
			t.Fatalf("divergent replay error = %v", err)
		}
		usage, err := spool.Usage()
		if err != nil || usage.PendingEvents != 1 {
			t.Fatalf("rejected fact was lost: %+v, %v", usage, err)
		}
		var quality, retainedRefusal bool
		var measuredLoss, codec *string
		if err := pool.QueryRow(ctx, "SELECT facts->'ingress' ? 'rtcp_quality', facts ? 'offer_refusal', "+
			"facts#>>'{egress,rtcp_quality,reported_loss_percent}', facts#>>'{egress,received_audio_codec}' FROM "+table+" WHERE logical_call=$1",
			strings.Repeat(order.call, 64)).Scan(&quality, &retainedRefusal, &measuredLoss, &codec); err != nil ||
			retainedRefusal != order.refusal || quality != order.hasQuality || quality && (measuredLoss == nil || *measuredLoss != "9") ||
			!quality && measuredLoss != nil || order.codec == "" && codec != nil ||
			order.codec != "" && (codec == nil || *codec != order.codec) {
			t.Fatalf("unexpected retained media: quality=%v, loss=%v, codec=%v, err=%v", quality, measuredLoss, codec, err)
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
