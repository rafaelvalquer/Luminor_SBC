package cdrspool

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
)

// importJournal adapts single-record fixtures without changing the production
// publisher contract.
func importJournal(ctx context.Context, path, state, node string, uid, gid uint32, cursor *journalCursor, put func(Event) error) error {
	return importDecodedJournal(ctx, path, state, node, uid, gid, cursor, func(events []Event) (int, error) {
		for i, event := range events {
			if err := ctx.Err(); err != nil {
				return i, err
			}
			if err := put(event); err != nil {
				return i, err
			}
		}
		return len(events), nil
	}, parseJournalLine, true)
}

func TestJournalReplayKeepsUnconfirmedAndPartialRows(t *testing.T) {
	inbox := filepath.Join(t.TempDir(), "outbox")
	path := filepath.Join(inbox, "events")
	if err := os.Mkdir(inbox, 0750); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(inbox, 0750); err != nil {
		t.Fatal(err)
	}
	first := "fixture-node|" + strings.Repeat("a", 32) + "|" + strings.Repeat("a", 64) + "|opensips|0|cdr.started|1|1728000000|0|0|-|0\n"
	second := strings.Replace(first, "started|1|", "answered|2|", 1)
	second = strings.Replace(second, "|0|-|0\n", "|200|-|0\n", 1)
	if err := os.WriteFile(path, []byte(first+second[:len(second)-1]), 0640); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, 0640); err != nil {
		t.Fatal(err)
	}
	state := t.TempDir()
	var cursor journalCursor
	unavailable := errors.New("spool unavailable")
	replay := func(put func(Event) error) error {
		return importJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, put)
	}
	if err := replay(func(Event) error { return unavailable }); !errors.Is(err, unavailable) || cursor.Offset != 0 {
		t.Fatalf("failure advanced cursor: %+v, err = %v", cursor, err)
	}
	var seen int
	record := func(Event) error { seen++; return nil }
	if err := replay(record); err != nil || seen != 1 || cursor.Offset != int64(len(first)) {
		t.Fatalf("partial row advanced cursor: %+v, records = %d, err = %v", cursor, seen, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != cursor {
		t.Fatalf("saved cursor = %+v, err = %v, expected %+v", saved, err, cursor)
	}
	cursor = saved
	if err := os.WriteFile(path, []byte(first+second), 0640); err != nil {
		t.Fatal(err)
	}
	if err := replay(record); err != nil || seen != 2 || cursor.Offset != int64(len(first+second)) {
		t.Fatalf("restart did not consume only the remaining row: %+v, records = %d, err = %v", cursor, seen, err)
	}
	if err := os.Truncate(path, 0); err != nil {
		t.Fatal(err)
	}
	if err := replay(record); !errors.Is(err, ErrInvalid) || seen != 2 {
		t.Fatalf("truncated journal accepted: records = %d, err = %v", seen, err)
	}
}

func TestSpoolRestartIgnoresJournalMetadata(t *testing.T) {
	state := exampleDir(t)
	cursor := journalCursor{Device: 1, Inode: 2, Offset: 3}
	if err := saveJournalCursor(state, cursor); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(state, journalCursorStage), []byte("partial"), 0600); err != nil {
		t.Fatal(err)
	}
	spool := openExample(t, state, Limits{Events: 1, Bytes: 4096})
	if _, err := os.Stat(filepath.Join(state, journalCursorStage)); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("staged cursor survived restart: %v", err)
	}
	if err := spool.Replay(context.Background(), func(context.Context, Event) error {
		t.Fatal("cursor sent to sink")
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if saved, err := loadJournalCursor(state); err != nil || saved != cursor {
		t.Fatalf("cursor lost on restart: %+v, err = %v", saved, err)
	}
}

func TestPendingRotationBlocksRestartUntilPredecessorIsSealed(t *testing.T) {
	path := rotationFixture(t)
	state := t.TempDir()
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	first := rotationRecord("started", 1, 0)
	second := rotationRecord("answered", 2, 200)
	writeRotationJournal(t, path, first)
	var cursor journalCursor
	if err := importJournal(context.Background(), path, state, "fixture-node", uid, gid, &cursor, func(Event) error { return nil }); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(path, path+journalPendingSuffix); err != nil {
		t.Fatal(err)
	}
	writeRotationJournal(t, path, second)
	for _, checkpoint := range []journalCursor{cursor, {}} {
		current := checkpoint
		if err := importJournal(context.Background(), path, state, "fixture-node", uid, gid, &current, func(Event) error {
			t.Fatal("read from an unsealed rotation")
			return nil
		}); !errors.Is(err, ErrInvalid) || current != checkpoint {
			t.Fatalf("rotation advanced cursor: %+v, err = %v", current, err)
		}
	}
	if pending, retained, err := journalUsage(path, uid, gid, cursor); !errors.Is(err, ErrInvalid) ||
		pending != uint64(len(second)) || retained != uint64(len(first+second)) {
		t.Fatalf("rotation usage: pending %d, retained %d, err = %v", pending, retained, err)
	}
	if err := os.Rename(path+journalPendingSuffix, path+".sealed"); err != nil {
		t.Fatal(err)
	}
	var seen []uint64
	cursor = journalCursor{} // Recover without any previously accepted checkpoint.
	for range 2 {
		if err := importJournal(context.Background(), path, state, "fixture-node", uid, gid, &cursor, func(event Event) error {
			seen = append(seen, event.Identity.Sequence)
			return nil
		}); err != nil {
			t.Fatal(err)
		}
	}
	if !slices.Equal(seen, []uint64{1, 2}) {
		t.Fatalf("unexpected handoff order: %v", seen)
	}
	if pending, retained, err := journalUsage(path, uid, gid, cursor); err != nil || pending != 0 ||
		retained != uint64(len(first+second)) {
		t.Fatalf("sealed predecessor counted as pending: pending %d, retained %d, err = %v", pending, retained, err)
	}
}

func TestJournalRotationResumesSealedThenActive(t *testing.T) {
	path := rotationFixture(t)
	state := t.TempDir()
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	var cursor journalCursor
	writeRotationJournal(t, path, rotationRecord("started", 1, 0))
	importOnce := func(put func(Event) error) error {
		return importJournal(context.Background(), path, state, "fixture-node", uid, gid, &cursor, put)
	}
	var seen []uint64
	record := func(event Event) error {
		seen = append(seen, event.Identity.Sequence)
		return nil
	}
	if err := importOnce(record); err != nil {
		t.Fatal(err)
	}
	first := cursor
	writeRotationJournal(t, path, rotationRecord("started", 1, 0)+rotationRecord("answered", 2, 200))
	if err := os.Rename(path, path+".sealed"); err != nil {
		t.Fatal(err)
	}
	unavailable := errors.New("spool unavailable")
	if err := importOnce(func(Event) error { return unavailable }); !errors.Is(err, unavailable) || cursor != first {
		t.Fatalf("producer advanced across unconfirmed predecessor: %+v, err = %v", cursor, err)
	}
	if err := importOnce(record); err != nil || !cursor.matches(first) || cursor.Offset <= first.Offset {
		t.Fatalf("predecessor did not drain while successor was absent: %+v, err = %v", cursor, err)
	}
	drained := cursor
	cursor, err := loadJournalCursor(state)
	if err != nil || cursor != drained {
		t.Fatalf("restart before successor lost predecessor: %+v, err = %v", cursor, err)
	}
	writeRotationJournal(t, path, "")
	staged := filepath.Join(state, journalCursorStage)
	if err := os.WriteFile(staged, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := importOnce(record); !errors.Is(err, os.ErrExist) || cursor != drained {
		t.Fatalf("failed successor checkpoint advanced cursor: %+v, err = %v", cursor, err)
	}
	if err := os.Remove(staged); err != nil {
		t.Fatal(err)
	}
	if err := importOnce(record); err != nil || cursor.matches(first) || cursor.Offset != 0 {
		t.Fatalf("empty successor was not checkpointed: %+v, err = %v", cursor, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != cursor {
		t.Fatalf("successor checkpoint = %+v, err = %v", saved, err)
	}
	cursor = saved
	writeRotationJournal(t, path, rotationRecord("ended", 3, 200))
	if err := importOnce(record); err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(seen, []uint64{1, 2, 3}) {
		t.Fatalf("replay sequence = %v", seen)
	}
}

func TestJournalRotationColdStartRejectsPartialSealed(t *testing.T) {
	path := rotationFixture(t)
	state := t.TempDir()
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	var cursor journalCursor
	first, second := rotationRecord("started", 1, 0), rotationRecord("answered", 2, 200)
	writeRotationJournal(t, path+".sealed", first+strings.TrimSuffix(second, "\n"))
	writeRotationJournal(t, path, rotationRecord("ended", 3, 200))
	var seen []uint64
	record := func(event Event) error {
		seen = append(seen, event.Identity.Sequence)
		return nil
	}
	replay := func() error {
		return importJournal(context.Background(), path, state, "fixture-node", uid, gid, &cursor, record)
	}
	if err := replay(); !errors.Is(err, ErrInvalid) || !slices.Equal(seen, []uint64{1}) || cursor.Offset != int64(len(first)) {
		t.Fatalf("incomplete sealed segment skipped: cursor = %+v, rows = %v, err = %v", cursor, seen, err)
	}
	if err := os.Rename(path+".sealed", path+".preserved"); err != nil {
		t.Fatal(err)
	}
	if err := replay(); !errors.Is(err, ErrInvalid) || !slices.Equal(seen, []uint64{1}) {
		t.Fatalf("missing predecessor skipped: cursor = %+v, rows = %v, err = %v", cursor, seen, err)
	}
}

func rotationFixture(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "journal")
	if err := os.Chmod(filepath.Dir(path), 0750); err != nil {
		t.Fatal(err)
	}
	return path
}

func writeRotationJournal(t *testing.T, path, body string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), 0640); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, 0640); err != nil {
		t.Fatal(err)
	}
}

func rotationRecord(phase string, sequence, status int) string {
	return fmt.Sprintf("fixture-node|%s|%s|opensips|0|cdr.%s|%d|1728000000|0|%d|-|0\n",
		strings.Repeat("a", 32), strings.Repeat("a", 64), phase, sequence, status)
}

func TestJournalReplayKeepsExistingMaximumLengthName(t *testing.T) {
	path := filepath.Join(filepath.Dir(rotationFixture(t)), strings.Repeat("j", 255))
	writeRotationJournal(t, path, rotationRecord("started", 1, 0))
	var cursor journalCursor
	var records int
	err := importJournal(context.Background(), path, t.TempDir(), "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func(Event) error {
		records++
		return nil
	})
	if err != nil || records != 1 {
		t.Fatalf("valid active journal with long filename rejected: events = %d, err = %v", records, err)
	}
}

func TestJournalBatchCheckpointsConfirmedPrefix(t *testing.T) {
	for _, stop := range []string{"queue-full", "canceled", "invalid-record"} {
		t.Run(stop, func(t *testing.T) {
			path, state := rotationFixture(t), t.TempDir()
			first := rotationRecord("started", 1, 0)
			second := rotationRecord("answered", 2, 200)
			third := rotationRecord("ended", 3, 200)
			if stop == "invalid-record" {
				third = "invalid\n"
			}
			writeRotationJournal(t, path, first+second+third)
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			var cursor journalCursor
			accepted := 0
			err := importJournal(ctx, path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func(Event) error {
				if accepted == 2 {
					return ErrFull
				}
				accepted++
				if stop == "canceled" && accepted == 2 {
					cancel()
				}
				return nil
			})
			want := map[string]error{"queue-full": ErrFull, "invalid-record": ErrInvalid, "canceled": context.Canceled}[stop]
			if !errors.Is(err, want) || accepted != 2 || cursor.Offset != int64(len(first+second)) {
				t.Fatalf("accepted = %d, checkpoint = %+v, error = %v", accepted, cursor, err)
			}
			if stop == "invalid-record" {
				var diagnostic *journalRecordError
				if !errors.As(err, &diagnostic) || diagnostic.problem != "malformed_record" || diagnostic.offset != int64(len(first+second)) {
					t.Fatalf("missing malformed record diagnostic: %+v, error = %v", diagnostic, err)
				}
			}
			saved, err := loadJournalCursor(state)
			if err != nil || saved != cursor {
				t.Fatalf("prefix not durable: %+v, error = %v", saved, err)
			}
		})
	}
}

func TestJournalRejectsShortSuccessBeforeSealedHandoff(t *testing.T) {
	path, state := rotationFixture(t), t.TempDir()
	writeRotationJournal(t, path+".sealed", rotationRecord("started", 1, 0)+rotationRecord("answered", 2, 200))
	writeRotationJournal(t, path, "")
	var cursor journalCursor
	err := importDecodedJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func([]Event) (int, error) {
		return 1, nil
	}, parseJournalLine, true)
	if !errors.Is(err, ErrInvalid) || cursor != (journalCursor{}) {
		t.Fatalf("short success changed the sealed checkpoint: cursor = %+v, err = %v", cursor, err)
	}
}

func TestJournalBatchResumesSealedAfterQueueFull(t *testing.T) {
	path, state := rotationFixture(t), exampleDir(t)
	prefix := rotationRecord("started", 1, 0) + rotationRecord("answered", 2, 200)
	writeRotationJournal(t, path+".sealed", prefix+rotationRecord("ended", 3, 200))
	// Use a distinct boot for the producer of the successor.
	successor := strings.Replace(rotationRecord("started", 1, 0), strings.Repeat("a", 32), strings.Repeat("b", 32), 1)
	writeRotationJournal(t, path, successor)
	spool := openExample(t, state, Limits{Events: 2, Bytes: 4096})
	var cursor journalCursor
	read := func() error {
		return importDecodedJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, spool.putBatch, parseJournalLine, true)
	}
	if err := read(); !errors.Is(err, ErrFull) || cursor.Offset != int64(len(prefix)) {
		t.Fatalf("sealed segment did not retain its durable prefix: cursor = %+v, err = %v", cursor, err)
	}
	predecessor := cursor
	delivered := make(map[Identity]int)
	drain := func() {
		t.Helper()
		if err := spool.Replay(context.Background(), func(_ context.Context, event Event) error {
			delivered[event.Identity]++
			return nil
		}); err != nil {
			t.Fatal(err)
		}
	}
	drain()
	if err := read(); err != nil || cursor.matches(predecessor) || cursor.Offset != 0 {
		t.Fatalf("sealed segment did not hand off at EOF: cursor = %+v, err = %v", cursor, err)
	}
	if err := read(); err != nil || cursor.Offset != int64(len(successor)) {
		t.Fatalf("successor did not drain from zero: cursor = %+v, err = %v", cursor, err)
	}
	drain()
	if len(delivered) != 4 {
		t.Fatalf("want four unique records, got %v", delivered)
	}
	for id, count := range delivered {
		if count != 1 {
			t.Fatalf("duplicate delivery %v: %d", id, count)
		}
	}
}

func TestJournalBatchRestartsAfterCheckpointFailure(t *testing.T) {
	path, state := rotationFixture(t), exampleDir(t)
	writeRotationJournal(t, path, rotationRecord("started", 1, 0)+
		rotationRecord("answered", 2, 200)+rotationRecord("ended", 3, 200))
	limits := Limits{Events: 3, Bytes: 4096}
	first, err := Open(state, limits)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	if err := os.WriteFile(filepath.Join(state, journalCursorStage), nil, 0600); err != nil {
		t.Fatal(err)
	}
	var cursor journalCursor
	replay := func(spool *Spool) error {
		return importDecodedJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, spool.putBatch, parseJournalLine, true)
	}
	if err := replay(first); !errors.Is(err, os.ErrExist) || cursor != (journalCursor{}) {
		t.Fatalf("checkpoint failure advanced cursor: %+v, error = %v", cursor, err)
	}
	usage, err := first.Usage()
	if err != nil || usage.PendingEvents != 3 {
		t.Fatalf("first batch did not persist all records: %+v, error = %v", usage, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != (journalCursor{}) {
		t.Fatalf("failed checkpoint reached disk: %+v, error = %v", saved, err)
	}
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}
	second := openExample(t, state, limits)
	if err := replay(second); err != nil {
		t.Fatal(err)
	}
	usage, err = second.Usage()
	if err != nil || usage.PendingEvents != 3 {
		t.Fatalf("replay with old cursor stored duplicates: %+v, error = %v", usage, err)
	}
}

func TestJournalPublicationBarrierFailureThenRestart(t *testing.T) {
	path, state := rotationFixture(t), exampleDir(t)
	first := rotationRecord("started", 1, 0)
	second := rotationRecord("answered", 2, 200)
	writeRotationJournal(t, path, first+second+"invalid\n")
	limits := Limits{Events: 3, Bytes: 4096}
	spool := openExample(t, state, limits)
	var cursor journalCursor
	read := func() error {
		return importDecodedJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, spool.putBatch, parseJournalLine, true)
	}

	// Keep the live flock, but give publication a closed directory descriptor.
	barrier, err := os.Open(state)
	if err != nil {
		t.Fatal(err)
	}
	if err := barrier.Close(); err != nil {
		t.Fatal(err)
	}
	original := spool.dir
	spool.dir = barrier
	err = read()
	spool.dir = original
	if !errors.Is(err, os.ErrClosed) || cursor != (journalCursor{}) {
		t.Fatalf("failed publication confirmed a prefix: cursor = %+v, err = %v", cursor, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != (journalCursor{}) {
		t.Fatalf("failed publication reached the checkpoint: saved = %+v, err = %v", saved, err)
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}
	spool = openExample(t, state, limits)
	err = read()
	var problem *journalRecordError
	if !errors.As(err, &problem) || problem.offset != int64(len(first+second)) || cursor.Offset != problem.offset {
		t.Fatalf("restart did not confirm exactly the valid prefix: cursor = %+v, err = %v", cursor, err)
	}
	usage, err := spool.Usage()
	if err != nil || usage.PendingEvents != 2 {
		t.Fatalf("restart did not reconcile both records: usage = %+v, err = %v", usage, err)
	}
}

func TestJournalBatchLimitDefersSealedHandoff(t *testing.T) {
	path, state := rotationFixture(t), t.TempDir()
	old := strings.Repeat(rotationRecord("started", 1, 0), 128)
	writeRotationJournal(t, path+".sealed", old)
	writeRotationJournal(t, path, "")
	var cursor journalCursor
	seen := 0
	read := func() error {
		return importJournal(context.Background(), path, state, "fixture-node", uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func(Event) error {
			seen++
			return nil
		})
	}
	if err := read(); err != nil || seen != 128 || cursor.Offset != int64(len(old)) {
		t.Fatalf("first pass promoted without checking EOF: %+v, records = %d, error = %v", cursor, seen, err)
	}
	prior := cursor
	if err := read(); err != nil || seen != 128 || cursor.matches(prior) || cursor.Offset != 0 {
		t.Fatalf("second pass did not promote at EOF: %+v, records = %d, error = %v", cursor, seen, err)
	}
}
