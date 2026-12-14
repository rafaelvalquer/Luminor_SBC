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
