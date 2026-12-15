//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func TestAuthorizedLegacyJournalRecovery(t *testing.T) {
	if os.Geteuid() != 0 || os.Getegid() != 0 {
		t.Skip("root-owned recovery authorizations require the isolated Linux root test")
	}
	prefix := rotationRecord("started", 1, 0)
	fragment := prefix[:64]
	resumed := rotationRecord("answered", 2, 200)
	tail := rotationRecord("ended", 3, 200)
	source := prefix + fragment + resumed + tail
	path := filepath.Join(t.TempDir(), "cdr", "events.log")
	if err := os.Mkdir(filepath.Dir(path), 0750); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(filepath.Dir(path), 0750); err != nil {
		t.Fatal(err)
	}
	writeRotationJournal(t, path, "")
	if err := os.WriteFile(path+".sealed", []byte(source), 0640); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path+".sealed", 0640); err != nil {
		t.Fatal(err)
	}
	file, position, err := openJournal(path+".sealed", 0, 0)
	if err != nil {
		t.Fatal(err)
	}
	if err := file.Close(); err != nil {
		t.Fatal(err)
	}
	position.Offset = int64(len(prefix))
	state := t.TempDir()
	if err := saveJournalCursor(state, position); err != nil {
		t.Fatal(err)
	}

	checksum := func(value string) string {
		sum := sha256.Sum256([]byte(value))
		return hex.EncodeToString(sum[:])
	}
	approval := journalRecovery{
		Version: 1, Device: position.Device, Inode: position.Inode, Size: int64(len(source)),
		Offset: position.Offset, Resume: int64(len(prefix + fragment)),
		SHA256: checksum(source), GapSHA256: checksum(fragment),
	}
	writeApproval := func(recovery journalRecovery) {
		t.Helper()
		raw, err := json.Marshal(recovery)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(journalRecoveryPath(path), raw, 0644); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(journalRecoveryPath(path), 0644); err != nil {
			t.Fatal(err)
		}
	}
	cursor := position
	replay := func(allow bool, publish journalPublisher) error {
		t.Helper()
		return importDecodedJournal(context.Background(), path, state, "fixture-node",
			0, 0, &cursor, publish, parseJournalLine, allow)
	}
	noPublish := func([]Event) (int, error) {
		t.Fatal("invalid or absent authorization published records")
		return 0, ErrInvalid
	}
	if err := replay(true, noPublish); !errors.Is(err, ErrInvalid) || cursor != position {
		t.Fatalf("legacy replay crossed the gap: %+v, %v", cursor, err)
	}
	bad := approval
	bad.GapSHA256 = checksum("wrong bytes")
	writeApproval(bad)
	if err := replay(true, noPublish); !errors.Is(err, ErrInvalid) || cursor != position {
		t.Fatalf("tampered authorization crossed the gap: %+v, %v", cursor, err)
	}
	bad = approval
	bad.SHA256 = checksum("different segment")
	writeApproval(bad)
	if err := replay(true, noPublish); !errors.Is(err, ErrInvalid) || cursor != position {
		t.Fatalf("wrong segment digest crossed the gap: %+v, %v", cursor, err)
	}
	check := func(proof journalRecovery) error {
		t.Helper()
		payload, err := json.Marshal(proof)
		if err != nil {
			t.Fatal(err)
		}
		return ValidateJournalRecovery(context.Background(), path+".sealed",
			"fixture-node", 0, 0, bytes.NewReader(payload))
	}
	if err := check(approval); err != nil {
		t.Fatalf("valid preflight: %v", err)
	}
	twoGaps := source + "another invalid row\n"
	if err := os.WriteFile(path+".sealed", []byte(twoGaps), 0640); err != nil {
		t.Fatal(err)
	}
	bad = approval
	bad.Size, bad.SHA256 = int64(len(twoGaps)), checksum(twoGaps)
	if err := check(bad); !errors.Is(err, ErrInvalid) {
		t.Fatalf("preflight authorized a second gap: %v", err)
	}
	if err := os.WriteFile(path+".sealed", []byte(source), 0640); err != nil {
		t.Fatal(err)
	}
	writeApproval(approval)
	if err := replay(false, noPublish); !errors.Is(err, ErrInvalid) || cursor != position {
		t.Fatalf("disabled recovery crossed the gap: %+v, %v", cursor, err)
	}
	failed := errors.New("injected persistence failure")
	if err := replay(true, func([]Event) (int, error) { return 0, failed }); !errors.Is(err, failed) || cursor != position {
		t.Fatalf("unconfirmed publication crossed the gap: %+v, %v", cursor, err)
	}
	saved, err := loadJournalCursor(state)
	if err != nil || saved != position {
		t.Fatalf("checkpoint advanced after failed publication: %+v, %v", saved, err)
	}
	cursor = saved
	var sequences []uint64
	if err := replay(true, func(events []Event) (int, error) {
		for _, event := range events {
			sequences = append(sequences, event.Identity.Sequence)
		}
		return len(events), nil
	}); err != nil || !reflect.DeepEqual(sequences, []uint64{2, 3}) || cursor.matches(position) || cursor.Offset != 0 {
		t.Fatalf("successful replay: cursor %+v, sequences %v, error %v", cursor, sequences, err)
	}
	if actual, err := os.ReadFile(path + ".sealed"); err != nil || string(actual) != source {
		t.Fatalf("recovery changed the evidence: %v", err)
	}
}
