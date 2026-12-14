package cdrspool

import (
	"errors"
	"fmt"
	"os"
	"strings"
	"sync"
	"syscall"
	"time"
)

const journalMetricsStaleAfter = 5 * time.Second

type journalMetrics struct {
	mu         sync.Mutex
	checked    time.Time
	checkpoint int64
	pending    uint64
	retained   uint64
	up         bool
}

func (metrics *journalMetrics) observe(path string, uid, gid uint32, cursor journalCursor, advanced bool, importErr error) {
	now := time.Now()
	pending, retained, measureErr := journalUsage(path, uid, gid, cursor)
	metrics.mu.Lock()
	defer metrics.mu.Unlock()
	metrics.checked = now
	if advanced {
		metrics.checkpoint = now.Unix()
	}
	metrics.pending, metrics.retained, metrics.up = pending, retained, importErr == nil && measureErr == nil
}

func journalUsage(path string, uid, gid uint32, cursor journalCursor) (pending, retained uint64, err error) {
	if err := validateJournalDirectory(path, uid, gid); err != nil {
		return 0, 0, err
	}
	openSize := func(name string) (journalCursor, uint64, error) {
		file, identity, err := openJournal(name, uid, gid)
		if err != nil {
			return identity, 0, err
		}
		defer file.Close()
		info, err := file.Stat()
		if err != nil {
			return identity, 0, err
		}
		return identity, uint64(info.Size()), nil
	}

	active, activeSize, activeErr := openSize(path)
	if activeErr != nil && !errors.Is(activeErr, os.ErrNotExist) {
		return 0, 0, activeErr
	}
	sealed, sealedSize, sealedErr := openSize(path + ".sealed")
	if sealedErr != nil && !errors.Is(sealedErr, os.ErrNotExist) &&
		!(activeErr == nil && errors.Is(sealedErr, syscall.ENAMETOOLONG)) {
		return 0, 0, sealedErr
	}
	if activeErr != nil && sealedErr != nil {
		return 0, 0, ErrInvalid
	}

	retained = activeSize + sealedSize
	pending = retained
	switch {
	case cursor.Inode == 0:
		return pending, retained, nil
	case cursor.matches(active) && uint64(cursor.Offset) <= activeSize:
		return activeSize - uint64(cursor.Offset), retained, nil
	case cursor.matches(sealed) && uint64(cursor.Offset) <= sealedSize:
		return pending - uint64(cursor.Offset), retained, nil
	default:
		return 0, 0, ErrInvalid
	}
}

func (metrics *journalMetrics) render(output *strings.Builder, now time.Time) {
	metrics.mu.Lock()
	defer metrics.mu.Unlock()

	var up, pending, retained uint64
	if now.Sub(metrics.checked) <= journalMetricsStaleAfter {
		pending, retained = metrics.pending, metrics.retained
		if metrics.up {
			up = 1
		}
	}
	for _, gauge := range []struct {
		name, help string
		value      uint64
	}{
		{"pending_bytes", "Logical bytes in the journal awaiting a durable spool checkpoint.", pending},
		{"retained_bytes", "Logical bytes in the active and sealed journal files.", retained},
		{"replay_up", "Whether the latest journal replay pass completed and its byte measurements are fresh.", up},
		{"last_checkpoint_timestamp_seconds", "Unix time of the latest durable journal checkpoint in this process.", uint64(metrics.checkpoint)},
	} {
		name := "luminor_sbc_cdr_journal_" + gauge.name
		fmt.Fprintf(output, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, gauge.value)
	}
}
