package cdrspool

import (
	"os"
	"strings"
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
