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

func TestPostgresRTCPW2RecycledDigestExceedsHistoricalBound(t *testing.T) {
	ctx, pool, schema := rtcpPostgresProof(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	writer := rtcpWriterProof(t, ctx, pool, schema)
	const node = "fixture-node"
	session := sha256.Sum256([]byte("recycled-ng-session"))
	generation := [16]byte{5}
	write := RTCPWindowSink(writer, schema)
	deliver := rtcpW2Sink(writer, schema, node)
	newPath := func(index int) mediatrace.RTCPMonologuePath {
		return mediatrace.RTCPMonologuePath{Generation: generation, Epoch: int64(index + 1),
			CreatedUS: 1_000_000 + int64(index)*10_000, Source: 0, Destination: 1}
	}
	ref := func(index int) mediatrace.RTCPAttemptRef {
		return mediatrace.RTCPAttemptRef{Node: node, Boot: [16]byte{1}, LogicalCall: [32]byte{byte(index)},
			Attempt: 1, Leg: mediatrace.RTCPIngress}
	}
	save := func(index int, path mediatrace.RTCPMonologuePath) {
		t.Helper()
		id := ref(index)
		insertRTCPParent(t, ctx, pool, schema, id, session)
		persistRTCPFixtureOutcome(t, ctx, PostgresSink(pool, schema), id)
		prefix := fmt.Sprintf("w2|%s|%x|%x|%d|%x|-", node, id.Boot, id.LogicalCall, id.Attempt, session)
		for _, line := range []string{
			fmt.Sprintf("%s|open|%x|%d|0|%d|%d|0|1|1", prefix, path.Generation, path.Epoch, path.CreatedUS, path.CreatedUS+100),
			fmt.Sprintf("%s|close|%x|%d|0|%d|%d|0|0|2", prefix, path.Generation, path.Epoch, path.CreatedUS, path.CreatedUS+200),
		} {
			event, err := parseRTCPWindowEvent([]byte(line), node)
			if err != nil {
				t.Fatal(err)
			}
			if err := write(ctx, event); err != nil {
				t.Fatal(err)
			}
		}
	}
	expect := func(path mediatrace.RTCPMonologuePath, want error) {
		t.Helper()
		event := mediatrace.RTCPObservation{Path: &path, ObservedUS: path.CreatedUS + 150,
			SessionKey: session, CaptureID: 271, ReporterSSRC: 7}
		if err := deliver(ctx, event, nil); !errors.Is(err, want) {
			t.Fatalf("creation %d: got %v, want %v", path.CreatedUS, err, want)
		}
	}
	const completedCalls = 40
	for index := 1; index <= completedCalls; index++ {
		save(index, newPath(index))
	}
	for index := 1; index <= completedCalls; index++ {
		expect(newPath(index), nil)
	}
	future := newPath(completedCalls + 1)
	expect(future, ErrRTCPParentUnverified)
	save(completedCalls+1, future)
	expect(future, nil)
	expect(newPath(1), nil)

	// A cut-only series cannot prove that it belongs to another incarnation.
	cutRef := ref(101)
	cut := fmt.Sprintf("w2|%s|%x|%x|%d|%x|-|cut|%x|%d|%d|0|%d|0|0|2",
		node, cutRef.Boot, cutRef.LogicalCall, cutRef.Attempt, session, generation, future.Epoch, future.Epoch+1, future.CreatedUS+175)
	event, err := parseRTCPWindowEvent([]byte(cut), node)
	if err != nil {
		t.Fatal(err)
	}
	if err := write(ctx, event); err != nil {
		t.Fatal(err)
	}
	expect(future, ErrRTCPParentUnverified)
	windows := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	if _, err := pool.Exec(ctx, "DELETE FROM "+windows+" WHERE logical_call=$1", hex.EncodeToString(cutRef.LogicalCall[:])); err != nil {
		t.Fatal(err)
	}
	expect(future, nil)
	save(102, future)
	expect(future, mediatrace.ErrRTCPAmbiguous)

	duplicate := ref(102)
	if _, err := pool.Exec(ctx, "DELETE FROM "+windows+" WHERE logical_call=$1", hex.EncodeToString(duplicate.LogicalCall[:])); err != nil {
		t.Fatal(err)
	}
	// The bound remains on actual incarnation competitors, not the digest's
	// lifetime history.
	for i := 1; i <= maxRTCPAdmissionWindows/2; i++ {
		competitor := future
		competitor.Epoch = int64(100 + i)
		save(102+i, competitor)
		if i == maxRTCPAdmissionWindows/2-1 {
			expect(future, nil)
		}
	}
	expect(future, ErrRTCPParentUnverified)

	history := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	var total, identities int
	if err := pool.QueryRow(ctx, "SELECT count(*),count(DISTINCT logical_call) FROM "+history).Scan(&total, &identities); err != nil ||
		total != completedCalls+1 || identities != total {
		t.Fatalf("unexpected history after replay and competition: %d rows, %d identities, %v", total, identities, err)
	}
}
