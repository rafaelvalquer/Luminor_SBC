package cdrspool

import (
	"os"
	"strings"
	"syscall"
	"testing"
	"time"
)

func TestJournalMetricsAccountForSealedBacklogAndStaleness(t *testing.T) {
	path := rotationFixture(t)
	writeRotationJournal(t, path+".sealed", "old bytes")
	writeRotationJournal(t, path, "new bytes")
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	old, cursor, err := openJournal(path+".sealed", uid, gid)
	if err != nil {
		t.Fatal(err)
	}
	old.Close()
	cursor.Offset = 4

	var metrics journalMetrics
	metrics.observe(path, uid, gid, cursor, true, nil)
	var sample strings.Builder
	metrics.render(&sample, metrics.checked)
	for _, want := range []string{
		"luminor_sbc_cdr_journal_pending_bytes 14\n",
		"luminor_sbc_cdr_journal_retained_bytes 18\n",
		"luminor_sbc_cdr_journal_replay_up 1\n",
	} {
		if !strings.Contains(sample.String(), want) {
			t.Fatalf("missing %q in sample %q", want, sample.String())
		}
	}
	sample.Reset()
	metrics.observe(path, uid, gid, cursor, false, ErrFull)
	metrics.render(&sample, metrics.checked)
	if !strings.Contains(sample.String(), "luminor_sbc_cdr_journal_replay_up 0\n") ||
		!strings.Contains(sample.String(), "luminor_sbc_cdr_journal_pending_bytes 14\n") ||
		!strings.Contains(sample.String(), "luminor_sbc_cdr_journal_retained_bytes 18\n") {
		t.Fatalf("full spool hid journal usage: %q", sample.String())
	}
	sample.Reset()
	metrics.render(&sample, metrics.checked.Add(journalMetricsStaleAfter+time.Second))
	if !strings.Contains(sample.String(), "luminor_sbc_cdr_journal_replay_up 0\n") ||
		!strings.Contains(sample.String(), "luminor_sbc_cdr_journal_pending_bytes 0\n") ||
		!strings.Contains(sample.String(), "luminor_sbc_cdr_journal_retained_bytes 0\n") ||
		strings.Contains(sample.String(), "luminor_sbc_cdr_journal_last_checkpoint_timestamp_seconds 0\n") {
		t.Fatalf("stale sample = %q", sample.String())
	}
}

func TestJournalStorageCountsAvailableBlocksAndInodes(t *testing.T) {
	stats := syscall.Statfs_t{Frsize: 4096, Bsize: 8192, Bfree: 40, Bavail: 20, Files: 128, Ffree: 3}
	want := journalStorage{up: 1, bytes: 81920, inodes: 3, totalInodes: 128}
	if got := storageFromStatfs(stats); got != want {
		t.Fatalf("sample = %+v, expected %+v", got, want)
	}
	stats.Bavail, stats.Ffree = 0, 0
	if got := storageFromStatfs(stats); got != (journalStorage{up: 1, totalInodes: 128}) {
		t.Fatalf("full filesystem reported as unavailable: %+v", got)
	}
	stats.Bavail, stats.Files, stats.Ffree = 1, 0, 3
	if got := storageFromStatfs(stats); got != (journalStorage{up: 1, bytes: 4096}) {
		t.Fatalf("unsupported inode stats reported as available: %+v", got)
	}
	stats.Bavail = ^uint64(0)
	if got := storageFromStatfs(stats); got != (journalStorage{}) {
		t.Fatalf("overflow reported as valid: %+v", got)
	}
}
