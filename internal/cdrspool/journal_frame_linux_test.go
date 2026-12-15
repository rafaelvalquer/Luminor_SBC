//go:build linux

package cdrspool

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"reflect"
	"strings"
	"testing"
)

func cdrFrameForTest(body string) string {
	body = strings.TrimSuffix(body, "\n")
	digest := sha256.Sum256([]byte(body))
	return cdrFrameStart + hex.EncodeToString(digest[:]) + "|" + body + cdrFrameEnd + "\n"
}

func TestCDRFrameResynchronizesAtEveryCut(t *testing.T) {
	first := cdrFrameForTest(rotationRecord("started", 1, 0))
	second := cdrFrameForTest(rotationRecord("answered", 2, 200))
	for cut := 1; cut < len(first)-1; cut++ {
		t.Run(fmt.Sprint(cut), func(t *testing.T) {
			event, gap, end, err := locateFramedCDR([]byte(first[:cut]+second), "fixture-node", false)
			if err != nil || event.Identity.Sequence != 2 || gap != cut || end != cut+len(second) {
				t.Fatalf("cut %d: sequence=%d gap=%d end=%d err=%v", cut, event.Identity.Sequence, gap, end, err)
			}
		})
	}
	for _, suffix := range []struct {
		text   string
		sealed bool
	}{
		{second, false},
		{"", true},
	} {
		withoutLF := strings.TrimSuffix(first, "\n")
		event, gap, end, err := locateFramedCDR([]byte(withoutLF+suffix.text), "fixture-node", suffix.sealed)
		if err != nil || event.Identity.Sequence != 1 || gap != 0 || end != len(withoutLF) {
			t.Fatalf("missing separator: sequence=%d gap=%d end=%d err=%v", event.Identity.Sequence, gap, end, err)
		}
	}
	if _, _, _, err := locateFramedCDR([]byte(strings.TrimSuffix(first, "\n")), "fixture-node", false); !errors.Is(err, io.EOF) {
		t.Fatalf("expected active frame to wait for delimiter: %v", err)
	}
}

func TestCDRFrameRefusesUnprovenPrefixes(t *testing.T) {
	first := cdrFrameForTest(rotationRecord("started", 1, 0))
	next := cdrFrameForTest(rotationRecord("answered", 2, 200))
	damaged := strings.Replace(first, "cdr.started", "cdr.ended", 1)
	legacy := rotationRecord("started", 1, 0)
	for _, input := range []string{
		damaged + legacy + next,
		"@unrecognized" + next,
		legacy[:64] + next,
	} {
		if _, _, _, err := locateFramedCDR([]byte(input), "fixture-node", false); !errors.Is(err, ErrInvalid) {
			t.Fatalf("uncertain source prefix was skipped: %v", err)
		}
	}
	event, gap, _, err := locateFramedCDR([]byte(damaged+next), "fixture-node", false)
	if err != nil || gap != len(damaged) || event.Identity.Sequence != 2 {
		t.Fatalf("malformed framed row not isolated: seq=%d gap=%d err=%v", event.Identity.Sequence, gap, err)
	}
	// The optional receive socket can contain arbitrary strings in the
	// legacy decoder. The v2 grammar still owns the reserved marker.
	reserved := strings.Replace(legacy, "|-|", "|receiver@address|", 1)
	if _, _, _, err := locateFramedCDR([]byte(cdrFrameForTest(reserved)), "fixture-node", false); !errors.Is(err, io.EOF) {
		t.Fatalf("reserved byte in body was accepted: %v", err)
	}
}

func TestCDRFrameAuditCommitsOnlyDurablePrefix(t *testing.T) {
	path := rotationFixture(t)
	writeRotationJournal(t, path, "")
	state := t.TempDir()
	first := cdrFrameForTest(rotationRecord("started", 1, 0))
	second := cdrFrameForTest(rotationRecord("answered", 2, 200))
	last := cdrFrameForTest(rotationRecord("ended", 3, 200))
	firstGap, secondGap := first[:3], second[:75]
	source := firstGap + first + secondGap + second + last
	writeRotationJournal(t, path+".sealed", source)

	var cursor journalCursor
	replay := func(put journalPublisher) error {
		t.Helper()
		return importDecodedJournal(context.Background(), path, state, "fixture-node",
			uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, put, parseJournalLine, true)
	}
	fail := errors.New("injected short spool publication")
	if err := replay(func(events []Event) (int, error) {
		if len(events) != 3 {
			t.Fatalf("expected three staged events, got %d", len(events))
		}
		return 1, fail
	}); !errors.Is(err, fail) || cursor.Offset != int64(len(firstGap)+len(first)) ||
		cursor.FrameGaps != 1 || cursor.FrameGapBytes != uint64(len(firstGap)) {
		t.Fatalf("unconfirmed loss advanced with failed publisher: cursor=%+v err=%v", cursor, err)
	}
	firstChain := cursor.FrameGapChain
	saved, err := loadJournalCursor(state)
	if err != nil || saved != cursor {
		t.Fatalf("checkpoint and audit differ after reopen: %+v %v", saved, err)
	}
	cursor = saved
	predecessor := cursor
	var sequences []uint64
	if err := replay(func(events []Event) (int, error) {
		for _, event := range events {
			sequences = append(sequences, event.Identity.Sequence)
		}
		return len(events), nil
	}); err != nil || !reflect.DeepEqual(sequences, []uint64{2, 3}) || cursor.matches(predecessor) ||
		cursor.Offset != 0 || cursor.FrameGaps != 2 || cursor.FrameGapBytes != uint64(len(firstGap)+len(secondGap)) ||
		cursor.FrameGapChain == firstChain || !cursor.journalFrameAudit.valid() {
		t.Fatalf("incomplete replay, audit or handoff: cursor=%+v sequences=%v err=%v", cursor, sequences, err)
	}
	if saved, err := loadJournalCursor(state); err != nil || saved != cursor {
		t.Fatalf("handoff discarded the framed audit: %+v %v", saved, err)
	}
	if got, err := os.ReadFile(path + ".sealed"); err != nil || string(got) != source {
		t.Fatalf("replay modified the fragment source: %v", err)
	}
}

func TestCDRFrameBoundAndScope(t *testing.T) {
	first := cdrFrameForTest(rotationRecord("started", 1, 0))
	for _, fixture := range []struct {
		name       string
		content    string
		sealed     bool
		commercial bool
		want       string
	}{
		{"active incomplete frame", first[:len(first)-2], false, true, ""},
		{"sealed incomplete frame", first[:len(first)-2], true, true, "incomplete_sealed_frame"},
		{"bounded resynchronization", cdrFrameStart + strings.Repeat("x", cdrFrameWindow) + first, false, true, "frame_resync_limit"},
		{"routing strict", first, false, false, "malformed_record"},
		{"legacy fragment stays blocked", "fixture-node|short" + first, false, true, "malformed_record"},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			path := rotationFixture(t)
			journal := path
			if fixture.sealed {
				writeRotationJournal(t, path, "")
				journal += ".sealed"
			}
			writeRotationJournal(t, journal, fixture.content)
			var cursor journalCursor
			err := importDecodedJournal(context.Background(), path, t.TempDir(), "fixture-node",
				uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func([]Event) (int, error) {
					t.Fatal("unexpected publication")
					return 0, ErrInvalid
				}, parseJournalLine, fixture.commercial)
			if cursor != (journalCursor{}) {
				t.Fatalf("cursor advanced past uncertain bytes: %+v", cursor)
			}
			if fixture.want == "" {
				if err != nil {
					t.Fatal(err)
				}
				return
			}
			var diagnostic *journalRecordError
			if !errors.As(err, &diagnostic) || diagnostic.problem != fixture.want {
				t.Fatalf("wanted %s, got %v", fixture.want, err)
			}
		})
	}
}

func TestCDRFrameAtSnapshotBoundaryAndLateSeparator(t *testing.T) {
	frame := strings.TrimSuffix(cdrFrameForTest(rotationRecord("started", 1, 0)), "\n")
	fragment := cdrFrameStart + strings.Repeat("x", cdrFrameWindow-len(frame)-len(cdrFrameStart))
	path := rotationFixture(t)
	writeRotationJournal(t, path, fragment+frame)
	state := t.TempDir()
	var cursor journalCursor
	published := 0
	replay := func() error {
		return importDecodedJournal(context.Background(), path, state, "fixture-node",
			uint32(os.Geteuid()), uint32(os.Getegid()), &cursor, func(events []Event) (int, error) {
				published += len(events)
				return len(events), nil
			}, parseJournalLine, true)
	}
	if err := replay(); err != nil || cursor.Offset != int64(cdrFrameWindow) || !cursor.FrameSeparatorPending ||
		cursor.FrameGapBytes != uint64(len(fragment)) || cursor.FrameGaps != 1 || published != 1 {
		t.Fatalf("complete frame at exact window limit: %+v events=%d err=%v", cursor, published, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != cursor {
		t.Fatalf("separator state did not survive restart: %+v %v", saved, err)
	}
	cursor = saved
	file, err := os.OpenFile(path, os.O_APPEND|os.O_WRONLY, 0)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := file.WriteString("\n"); err != nil {
		t.Fatal(err)
	}
	if err := file.Close(); err != nil {
		t.Fatal(err)
	}
	if err := replay(); err != nil || cursor.Offset != saved.Offset+1 || cursor.FrameSeparatorPending ||
		cursor.journalFrameAudit != saved.journalFrameAudit || published != 1 {
		t.Fatalf("late separator did not preserve proven progress: %+v events=%d err=%v", cursor, published, err)
	}

	// A complete frame at the exact same boundary is also safe to hand
	// over when encountered for the first time in a sealed segment.
	sealed := rotationFixture(t)
	writeRotationJournal(t, sealed, "")
	writeRotationJournal(t, sealed+".sealed", fragment+frame)
	var rotated journalCursor
	err = importDecodedJournal(context.Background(), sealed, t.TempDir(), "fixture-node",
		uint32(os.Geteuid()), uint32(os.Getegid()), &rotated, func(events []Event) (int, error) {
			return len(events), nil
		}, parseJournalLine, true)
	if err != nil || rotated.Offset != 0 || rotated.FrameSeparatorPending || rotated.FrameGaps != 1 {
		t.Fatalf("exact sealed frame boundary: %+v %v", rotated, err)
	}
}

func TestCDRFrameShortTrailerCannotBorrowNextMarker(t *testing.T) {
	first := cdrFrameForTest(rotationRecord("started", 1, 0))
	second := cdrFrameForTest(rotationRecord("answered", 2, 200))
	truncated := first[:len(first)-2]
	if _, _, _, err := locateFramedCDR([]byte(truncated+second[:1]), "fixture-node", true); !errors.Is(err, io.EOF) {
		t.Fatalf("an incomplete trailer borrowed the next marker: %v", err)
	}
	event, gap, end, err := locateFramedCDR([]byte(truncated+second), "fixture-node", true)
	if err != nil || event.Identity.Sequence != 2 || gap != len(truncated) || end != len(truncated+second) {
		t.Fatalf("next intact frame was not recovered: seq=%d gap=%d end=%d err=%v", event.Identity.Sequence, gap, end, err)
	}
}
