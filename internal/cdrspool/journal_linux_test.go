package cdrspool

import (
	"context"
	"errors"
	"os"
	"path/filepath"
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
