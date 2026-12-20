//go:build linux

package cdrspool

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"testing"

	"github.com/jackc/pgx/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func TestPostgresRTCPW2RetriesOnlyLaterUnwitnessedIncarnation(t *testing.T) {
	ctx, pool, schema := rtcpPostgresProof(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	writer := rtcpWriterProof(t, ctx, pool, schema)
	const node = "fixture-node"
	session := sha256.Sum256([]byte("same-ng-digest-across-two-incarnations"))
	generation := [16]byte{3}
	old := mediatrace.RTCPAttemptRef{Node: node, Boot: [16]byte{1}, LogicalCall: [32]byte{2},
		Attempt: 2, Leg: mediatrace.RTCPIngress, NGBranch: "br2"}
	later := old
	later.LogicalCall = [32]byte{4}
	save := func(ref mediatrace.RTCPAttemptRef, epoch, created, start, end int64) {
		t.Helper()
		insertRTCPParent(t, ctx, pool, schema, ref, session)
		persistRTCPFixtureOutcome(t, ctx, PostgresSink(pool, schema), ref)
		prefix := fmt.Sprintf("w2|%s|%x|%x|%d|%x|%s", node, ref.Boot, ref.LogicalCall, ref.Attempt, session, ref.NGBranch)
		write := RTCPWindowSink(writer, schema)
		for _, receipt := range []string{
			fmt.Sprintf("%s|open|%x|%d|0|%d|%d|0|1|1", prefix, generation, epoch, created, start),
			fmt.Sprintf("%s|close|%x|%d|0|%d|%d|0|0|2", prefix, generation, epoch, created, end),
		} {
			event, err := parseRTCPWindowEvent([]byte(receipt), node)
			if err != nil {
				t.Fatal(err)
			}
			if err := write(ctx, event); err != nil {
				t.Fatal(err)
			}
		}
	}
	save(old, 5, 1_000_000, 1_010_000, 1_020_000)
	deliver := rtcpW2Sink(writer, schema, node)
	expect := func(path mediatrace.RTCPMonologuePath, when int64, want error) {
		t.Helper()
		event := mediatrace.RTCPObservation{Path: &path, ObservedUS: when, SessionKey: session, CaptureID: 271, ReporterSSRC: 7}
		if err := deliver(ctx, event, nil); !errors.Is(err, want) {
			t.Fatalf("epoch %d creation %d at %d: got %v, want %v", path.Epoch, path.CreatedUS, when, err, want)
		}
	}
	original := mediatrace.RTCPMonologuePath{Generation: generation, Epoch: 5, CreatedUS: 1_000_000, Source: 0, Destination: 1}
	expect(original, 1_015_000, nil)
	pending := original
	pending.Epoch = 6
	expect(pending, 1_025_000, mediatrace.ErrRTCPUnmatched)

	next := original
	next.Epoch, next.CreatedUS = 8, 1_030_000
	expect(next, 1_045_000, ErrRTCPParentUnverified)
	historical := next
	historical.CreatedUS = 1_015_000
	expect(historical, 1_045_000, mediatrace.ErrRTCPUnmatched)
	unknownDaemon := next
	unknownDaemon.Generation = [16]byte{9}
	expect(unknownDaemon, 1_045_000, mediatrace.ErrRTCPUnmatched)
	nonAdvancing := next
	nonAdvancing.Epoch = 5
	expect(nonAdvancing, 1_045_000, mediatrace.ErrRTCPUnmatched)
	invalidPath := next
	invalidPath.Destination = invalidPath.Source
	expect(invalidPath, 1_045_000, mediatrace.ErrRTCPUnmatched)
	expect(next, 1_029_999, mediatrace.ErrRTCPUnmatched)

	save(later, next.Epoch, next.CreatedUS, 1_040_000, 1_060_000)
	expect(next, 1_045_000, nil)
	expect(next, 1_045_000, nil)
	pending = next
	pending.Epoch++
	expect(pending, 1_065_000, mediatrace.ErrRTCPUnmatched)
	expect(original, 1_015_000, nil)

	history := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	for _, ref := range []mediatrace.RTCPAttemptRef{old, later} {
		var count int
		if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+history+" WHERE logical_call=$1",
			hex.EncodeToString(ref.LogicalCall[:])).Scan(&count); err != nil || count != 1 {
			t.Fatalf("unexpected history for %x: %d %v", ref.LogicalCall, count, err)
		}
	}
}
