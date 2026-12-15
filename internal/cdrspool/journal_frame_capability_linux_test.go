//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestJournalFrameCapabilityRequiresRunningSpoolAndMatchingJournal(t *testing.T) {
	journal := rotationFixture(t)
	writeRotationJournal(t, journal, "")
	admission := admissionPath(t)
	supervisor, err := startAdmissionSupervisor(admission, "sbc-a", exampleDir(t), Limits{Events: 1, Bytes: 8192})
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
		defer cancel()
		if err := supervisor.shutdown(ctx); err != nil {
			t.Error(err)
		}
	}()

	path := filepath.Join(filepath.Dir(admission), "metrics.sock")
	server, listener, err := supervisor.metricsEndpoint(path, false, EVIConfig{
		Journal: journal, PublisherUID: uint32(os.Geteuid()), WriterGID: uint32(os.Getegid()),
	})
	if err != nil {
		t.Fatal(err)
	}
	serveJournalCapabilityFixture(t, server, listener)

	verify := func(socket, file string) error {
		t.Helper()
		ctx, cancel := context.WithTimeout(t.Context(), time.Second)
		defer cancel()
		return VerifyActiveJournalFrame(ctx, socket, file)
	}
	if err := verify(path, journal); err != nil {
		t.Fatalf("running spool on the same journal was rejected: %v", err)
	}
	for _, fixture := range []struct {
		name, tail string
		allowed    bool
	}{
		{"legacy complete boundary", "fixture-node|row\n", true},
		{"legacy partial boundary", "fixture-node|partial", false},
		{"framed partial marker", "fixture-node|row\n@LUMINOR-", true},
		{"framed partial with overlapping marker", "@LUMINOR-CDR/2@LUMINOR", true},
		{"unknown marker", "fixture-node|row\n@unrecognized", false},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			writeRotationJournal(t, journal, fixture.tail)
			if err := verify(path, journal); (err == nil) != fixture.allowed {
				t.Fatalf("writer boundary verification: %v", err)
			}
		})
	}
	writeRotationJournal(t, journal, "")
	other := filepath.Join(filepath.Dir(journal), "other.log")
	writeRotationJournal(t, other, "")
	if err := verify(path, other); !errors.Is(err, ErrInvalid) {
		t.Fatalf("different journal inode was accepted: %v", err)
	}
	link := filepath.Join(filepath.Dir(journal), "link.log")
	if err := os.Symlink(journal, link); err != nil {
		t.Fatal(err)
	}
	if err := verify(path, link); err == nil {
		t.Fatal("symlink to journal was accepted")
	}

	oldPath := filepath.Join(filepath.Dir(admission), "old.sock")
	oldListener, err := net.ListenUnix("unix", &net.UnixAddr{Name: oldPath, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	oldMux := http.NewServeMux()
	oldMux.HandleFunc("GET /metrics", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte("luminor_sbc_cdr_journal_replay_up 1\n"))
	})
	serveJournalCapabilityFixture(t, &http.Server{Handler: oldMux}, oldListener)
	if err := verify(oldPath, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("spool with metrics but without capability was accepted: %v", err)
	}

	if err := os.Chmod(filepath.Dir(journal), 0770); err != nil {
		t.Fatal(err)
	}
	if err := verify(path, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("spool advertised an unsafe journal directory: %v", err)
	}
	if err := os.Chmod(filepath.Dir(journal), 0750); err != nil {
		t.Fatal(err)
	}

	ctx, cancel := context.WithTimeout(t.Context(), admissionIOTimeout)
	defer cancel()
	if err := supervisor.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if err := verify(path, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("stopped spool still advertised capability: %v", err)
	}
}

func serveJournalCapabilityFixture(t *testing.T, server *http.Server, listener *net.UnixListener) {
	t.Helper()
	done := make(chan error, 1)
	go func() { done <- server.Serve(listener) }()
	t.Cleanup(func() {
		_ = server.Close()
		_ = listener.Close()
		if err := <-done; !errors.Is(err, http.ErrServerClosed) {
			t.Errorf("metrics fixture: %v", err)
		}
	})
}
