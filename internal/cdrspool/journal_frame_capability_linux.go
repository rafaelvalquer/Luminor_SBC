//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"syscall"
)

const (
	journalFrameCapabilityRoute = "/journal/cdr-frame-v2"
	journalFrameContentType     = "text/plain; charset=utf-8"
)

func journalFrameCapability(device, inode uint64) string {
	return fmt.Sprintf("v2 %d:%d\n", device, inode)
}

func (supervisor *admissionSupervisor) serveJournalFrameCapability(w http.ResponseWriter, journal EVIConfig) {
	w.Header().Set("Cache-Control", "no-store")
	supervisor.mu.Lock()
	stopping := supervisor.stopping
	supervisor.mu.Unlock()
	if stopping || journal.Journal == "" ||
		validateJournalDirectory(journal.Journal, journal.PublisherUID, journal.WriterGID) != nil {
		http.Error(w, "CDR journal capability unavailable", http.StatusServiceUnavailable)
		return
	}
	file, identity, err := openJournal(journal.Journal, journal.PublisherUID, journal.WriterGID)
	if err != nil {
		http.Error(w, "CDR journal capability unavailable", http.StatusServiceUnavailable)
		return
	}
	defer file.Close()

	w.Header().Set("Content-Type", journalFrameContentType)
	_, _ = io.WriteString(w, journalFrameCapability(identity.Device, identity.Inode))
}

func framedWriterBoundary(file *os.File, size int64) error {
	if size == 0 {
		return nil
	}
	start := max(0, size-int64(cdrFrameWindow))
	tail := make([]byte, size-start)
	if _, err := file.ReadAt(tail, start); err != nil {
		return err
	}
	newline := bytes.LastIndexByte(tail, '\n')
	if newline == len(tail)-1 {
		return nil
	}
	if newline < 0 && start != 0 {
		return ErrInvalid
	}
	record := tail[newline+1:]
	if len(record) > cdrFrameWindow-cdrFrameMaxBytes || !framedCDRIntent(record) {
		return ErrInvalid
	}
	return nil
}

// VerifyActiveJournalFrame confirms that the running CDR spool can read frame
// v2 from the same journal inode seen by the caller. A capable spool binary
// installed on disk does not provide this proof.
func VerifyActiveJournalFrame(ctx context.Context, socketPath, journalPath string) error {
	if !filepath.IsAbs(socketPath) || filepath.Clean(socketPath) != socketPath ||
		!filepath.IsAbs(journalPath) || filepath.Clean(journalPath) != journalPath {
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
	stat := info.Sys().(*syscall.Stat_t)
	if info.Mode() != 0640 || stat.Nlink != 1 {
		return ErrInvalid
	}
	if err := framedWriterBoundary(file, info.Size()); err != nil {
		return err
	}
	if err := verifyJournalCapabilityResponse(ctx, socketPath, journalFrameCapabilityRoute, journalFrameCapability(stat.Dev, stat.Ino), false); err != nil {
		return err
	}
	current, err := os.Lstat(journalPath)
	if err != nil {
		return err
	}
	if current.Mode() != 0640 || !os.SameFile(info, current) ||
		current.Sys().(*syscall.Stat_t).Nlink != 1 {
		return ErrInvalid
	}
	return nil
}

func verifyJournalCapabilityResponse(ctx context.Context, socketPath, route, expected string, requireNoStore bool) error {
	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "unix", socketPath)
		},
		DisableKeepAlives: true,
	}
	client := &http.Client{
		Transport: transport,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://localhost"+route, nil)
	if err != nil {
		return err
	}
	response, err := client.Do(request)
	if err != nil {
		return err
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK || response.Header.Get("Content-Type") != journalFrameContentType ||
		(requireNoStore && response.Header.Get("Cache-Control") != "no-store") {
		return ErrInvalid
	}
	body, err := io.ReadAll(io.LimitReader(response.Body, int64(len(expected)+1)))
	if err != nil {
		return err
	}
	if string(body) != expected {
		return ErrInvalid
	}
	return nil
}
