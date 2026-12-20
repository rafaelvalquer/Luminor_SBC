package cdrspool

import (
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"syscall"
	"time"
)

const journalMetricsStaleAfter = 5 * time.Second

type journalMetrics struct {
	mu           sync.Mutex
	checked      time.Time
	checkpoint   int64
	pending      uint64
	retained     uint64
	up           bool
	storage      journalStorage
	blocked      uint64
	routingProof routingJournalProof
}

func (metrics *journalMetrics) observe(path string, uid, gid uint32, cursor journalCursor, advanced bool, importErr error) {
	metrics.observePass(path, uid, gid, cursor, advanced, importErr, routingJournalProof{})
}

func (metrics *journalMetrics) observePass(path string, uid, gid uint32, cursor journalCursor, advanced bool, importErr error, routingBefore routingJournalProof) {
	now := time.Now()
	pending, retained, measureErr := journalUsage(path, uid, gid, cursor)
	storage := measureJournalStorage(path, uid, gid)
	var proof routingJournalProof
	if routingBefore.inode != 0 && importErr == nil && measureErr == nil {
		if file, current, err := openRoutingProvenanceJournal(path, uid, gid); err == nil {
			_ = file.Close()
			if current == routingBefore {
				proof = current
			}
		}
	}
	metrics.mu.Lock()
	defer metrics.mu.Unlock()
	metrics.checked = now
	metrics.storage = storage
	if importErr != nil {
		metrics.blocked++
	}
	if advanced {
		metrics.checkpoint = now.Unix()
	}
	metrics.pending, metrics.retained, metrics.up = pending, retained, importErr == nil && measureErr == nil
	metrics.routingProof = proof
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
	predecessor, predecessorSize, predecessorErr := openSize(path + journalPendingSuffix)
	rotationPending := predecessorErr == nil
	if !rotationPending {
		if !errors.Is(predecessorErr, os.ErrNotExist) && !(activeErr == nil && errors.Is(predecessorErr, syscall.ENAMETOOLONG)) {
			return 0, 0, predecessorErr
		}
		predecessor, predecessorSize, predecessorErr = openSize(path + ".sealed")
	}
	if predecessorErr != nil && !errors.Is(predecessorErr, os.ErrNotExist) &&
		!(activeErr == nil && errors.Is(predecessorErr, syscall.ENAMETOOLONG)) {
		return 0, 0, predecessorErr
	}
	if (activeErr != nil && predecessorErr != nil) || (activeErr == nil && predecessor.matches(active)) {
		return 0, 0, ErrInvalid
	}

	if rotationPending {
		err = ErrInvalid
	}
	retained = activeSize + predecessorSize
	pending = retained
	switch {
	case cursor.Inode == 0:
		return pending, retained, err
	case cursor.matches(active) && uint64(cursor.Offset) <= activeSize:
		pending = activeSize - uint64(cursor.Offset)
		return pending, retained, err
	case cursor.matches(predecessor) && uint64(cursor.Offset) <= predecessorSize:
		return pending - uint64(cursor.Offset), retained, err
	default:
		return 0, 0, ErrInvalid
	}
}

func (metrics *journalMetrics) render(output *strings.Builder, now time.Time) {
	metrics.renderJournal(output, now, "luminor_sbc_cdr_journal_", false)
}

func (metrics *journalMetrics) renderJournal(output *strings.Builder, now time.Time, prefix string, includeBlocked bool) {
	metrics.mu.Lock()
	defer metrics.mu.Unlock()

	var up, pending, retained uint64
	var storage journalStorage
	if now.Sub(metrics.checked) <= journalMetricsStaleAfter {
		pending, retained = metrics.pending, metrics.retained
		storage = metrics.storage
		if metrics.up {
			up = 1
		}
	}
	for _, gauge := range []struct {
		name, help string
		value      uint64
	}{
		{"filesystem_stats_up", "Whether journal filesystem statistics are available and fresh.", storage.up},
		{"filesystem_available_bytes", "Bytes available to unprivileged users on the journal filesystem.", storage.bytes},
		{"filesystem_available_inodes", "Free inodes reported for the journal filesystem.", storage.inodes},
		{"filesystem_total_inodes", "Total inodes on the journal filesystem, or zero when not reported.", storage.totalInodes},
		{"pending_bytes", "Logical bytes in the journal awaiting a durable spool checkpoint.", pending},
		{"retained_bytes", "Logical bytes in the active and predecessor journal files.", retained},
		{"replay_up", "Whether the latest journal replay pass completed and its byte measurements are fresh.", up},
		{"last_checkpoint_timestamp_seconds", "Unix time of the latest durable journal checkpoint in this process.", uint64(metrics.checkpoint)},
	} {
		name := prefix + gauge.name
		fmt.Fprintf(output, "# HELP %s %s\n# TYPE %s gauge\n%s %d\n", name, gauge.help, name, name, gauge.value)
	}
	if includeBlocked {
		name := prefix + "blocked_passes_total"
		fmt.Fprintf(output, "# HELP %s Journal import passes that stopped before completing.\n# TYPE %s counter\n%s %d\n",
			name, name, name, metrics.blocked)
	}
}

type journalStorage struct {
	up, bytes, inodes, totalInodes uint64
}

func measureJournalStorage(path string, uid, gid uint32) journalStorage {
	if err := validateJournalDirectory(path, uid, gid); err != nil {
		return journalStorage{}
	}
	var stats syscall.Statfs_t
	if err := syscall.Statfs(filepath.Dir(path), &stats); err != nil {
		return journalStorage{}
	}
	return storageFromStatfs(stats)
}

func storageFromStatfs(stats syscall.Statfs_t) journalStorage {
	blockSize := stats.Frsize
	if blockSize == 0 {
		blockSize = stats.Bsize
	}
	if blockSize < 1 || stats.Bavail > math.MaxUint64/uint64(blockSize) {
		return journalStorage{}
	}
	sample := journalStorage{up: 1, bytes: stats.Bavail * uint64(blockSize), totalInodes: stats.Files}
	if stats.Files != 0 {
		if stats.Ffree > stats.Files {
			return journalStorage{}
		}
		sample.inodes = stats.Ffree
	}
	return sample
}
