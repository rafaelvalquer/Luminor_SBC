//go:build linux

package cdrspool

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"syscall"
	"time"
)

const routingProvenanceCapabilityRoute = "/journal/routing-provenance-r2"
const routingEvaluationCapabilityRoute = "/journal/routing-evaluation-r3"
const routingRelayAffinityCapabilityRoute = "/journal/routing-relay-affinity-r4"
const mediaCodecsCapabilityRoute = "/journal/media-codecs-m3"
const mediaRefusalCapabilityRoute = "/journal/media-refusal-mf1"

type routingJournalProof struct {
	device, inode       uint64
	dirDevice, dirInode uint64
}

func routingJournalCapability(format string, proof routingJournalProof) string {
	return fmt.Sprintf("%s %d:%d\n", format, proof.device, proof.inode)
}

// A capability must still refer to the validated file at its canonical name,
// and to the journal directory that contained it during import.
func routingJournalFileProof(path string, info os.FileInfo) (routingJournalProof, error) {
	physical, err := filepath.EvalSymlinks(path)
	if err != nil || physical != path || !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return routingJournalProof{}, ErrInvalid
	}
	parent, err := os.Lstat(filepath.Dir(path))
	if err != nil {
		return routingJournalProof{}, err
	}
	current, err := os.Lstat(path)
	if err != nil {
		return routingJournalProof{}, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	currentStat := current.Sys().(*syscall.Stat_t)
	dirStat := parent.Sys().(*syscall.Stat_t)
	if info.Mode() != 0640 || stat.Nlink != 1 || current.Mode() != 0640 || currentStat.Nlink != 1 ||
		!os.SameFile(info, current) || stat.Uid != currentStat.Uid || stat.Gid != currentStat.Gid ||
		!parent.IsDir() || parent.Mode().Perm() != 0750 || dirStat.Uid != stat.Uid || dirStat.Gid != stat.Gid {
		return routingJournalProof{}, ErrInvalid
	}
	return routingJournalProof{stat.Dev, stat.Ino, dirStat.Dev, dirStat.Ino}, nil
}

func openRoutingProvenanceJournal(path string, uid, gid uint32) (*os.File, routingJournalProof, error) {
	file, _, err := openJournal(path, uid, gid)
	if err != nil {
		return nil, routingJournalProof{}, err
	}
	info, err := file.Stat()
	if err != nil {
		_ = file.Close()
		return nil, routingJournalProof{}, err
	}
	stat := info.Sys().(*syscall.Stat_t)
	if stat.Uid != uid || stat.Gid != gid {
		_ = file.Close()
		return nil, routingJournalProof{}, ErrInvalid
	}
	proof, err := routingJournalFileProof(path, info)
	if err != nil {
		_ = file.Close()
		return nil, routingJournalProof{}, err
	}
	return file, proof, nil
}

func routingWriterBoundary(file *os.File, size int64) error {
	if size == 0 {
		return nil
	}
	var tail [1]byte
	if _, err := file.ReadAt(tail[:], size-1); err != nil {
		return err
	}
	if tail[0] != '\n' {
		return ErrInvalid
	}
	return nil
}

func (metrics *routingReplayMetrics) importHealthy(proof routingJournalProof, now time.Time) bool {
	if metrics == nil || metrics.worker == nil || metrics.workerDone == nil || metrics.worker.Err() != nil || proof.inode == 0 {
		return false
	}
	select {
	case <-metrics.workerDone:
		return false
	default:
	}
	metrics.journal.mu.Lock()
	defer metrics.journal.mu.Unlock()
	return metrics.journal.up && now.Sub(metrics.journal.checked) <= journalMetricsStaleAfter && metrics.journal.routingProof == proof
}

func (supervisor *admissionSupervisor) serveRoutingJournalCapability(w http.ResponseWriter, format string) {
	w.Header().Set("Cache-Control", "no-store")
	unavailable := func() { http.Error(w, "Routing journal capability unavailable", http.StatusServiceUnavailable) }
	supervisor.mu.Lock()
	stopping, metrics := supervisor.stopping, supervisor.routing
	supervisor.mu.Unlock()
	if stopping || metrics == nil || metrics.path == "" {
		unavailable()
		return
	}
	file, proof, err := openRoutingProvenanceJournal(metrics.path, metrics.uid, metrics.gid)
	if err != nil {
		unavailable()
		return
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || routingWriterBoundary(file, info.Size()) != nil {
		unavailable()
		return
	}
	stat := info.Sys().(*syscall.Stat_t)
	if stat.Uid != metrics.uid || stat.Gid != metrics.gid {
		unavailable()
		return
	}
	current, err := routingJournalFileProof(metrics.path, info)
	supervisor.mu.Lock()
	ready := err == nil && current == proof && !supervisor.stopping && metrics.importHealthy(proof, time.Now())
	supervisor.mu.Unlock()
	if !ready {
		unavailable()
		return
	}
	w.Header().Set("Content-Type", journalFrameContentType)
	_, _ = io.WriteString(w, routingJournalCapability(format, proof))
}

// VerifyActiveRoutingProvenance confirms a live r2-capable import worker on
// the exact routing journal seen by the prospective writer.
func VerifyActiveRoutingProvenance(ctx context.Context, socketPath, journalPath string) error {
	return verifyActiveRoutingJournal(ctx, socketPath, journalPath, routingProvenanceCapabilityRoute, "r2")
}

// VerifyActiveRoutingEvaluation confirms r3 support on the same journal inode.
func VerifyActiveRoutingEvaluation(ctx context.Context, socketPath, journalPath string) error {
	return verifyActiveRoutingJournal(ctx, socketPath, journalPath, routingEvaluationCapabilityRoute, "r3")
}

// VerifyActiveRoutingRelayAffinity confirms support for r4 on the active journal.
func VerifyActiveRoutingRelayAffinity(ctx context.Context, socketPath, journalPath string) error {
	return verifyActiveRoutingJournal(ctx, socketPath, journalPath, routingRelayAffinityCapabilityRoute, "r4")
}

// VerifyActiveMediaCodecs confirms m3 support on the same journal inode.
func VerifyActiveMediaCodecs(ctx context.Context, socketPath, journalPath string) error {
	return verifyActiveRoutingJournal(ctx, socketPath, journalPath, mediaCodecsCapabilityRoute, "m3")
}

// VerifyActiveMediaRefusal confirms mf1 support on the same journal inode.
func VerifyActiveMediaRefusal(ctx context.Context, socketPath, journalPath string) error {
	return verifyActiveRoutingJournal(ctx, socketPath, journalPath, mediaRefusalCapabilityRoute, "mf1")
}

func verifyActiveRoutingJournal(ctx context.Context, socketPath, journalPath, route, format string) error {
	if !filepath.IsAbs(socketPath) || filepath.Clean(socketPath) != socketPath ||
		!filepath.IsAbs(journalPath) || filepath.Clean(journalPath) != journalPath {
		return ErrInvalid
	}
	physicalSocket, err := filepath.EvalSymlinks(socketPath)
	if err != nil {
		return err
	}
	if physicalSocket != socketPath {
		return ErrInvalid
	}
	file, err := os.OpenFile(journalPath, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return err
	}
	proof, err := routingJournalFileProof(journalPath, info)
	if err != nil {
		return err
	}
	if err := routingWriterBoundary(file, info.Size()); err != nil {
		return err
	}
	if err := verifyJournalCapabilityResponse(ctx, socketPath, route, routingJournalCapability(format, proof), true); err != nil {
		return err
	}
	current, err := file.Stat()
	if err != nil {
		return err
	}
	if err := routingWriterBoundary(file, current.Size()); err != nil {
		return err
	}
	currentProof, err := routingJournalFileProof(journalPath, current)
	if err != nil || currentProof != proof {
		return ErrInvalid
	}
	return nil
}
