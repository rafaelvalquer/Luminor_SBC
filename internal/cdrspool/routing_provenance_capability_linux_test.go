//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func verifyRoutingFixture(t *testing.T, socket, journal string) error {
	t.Helper()
	ctx, cancel := context.WithTimeout(t.Context(), time.Second)
	defer cancel()
	return VerifyActiveRoutingProvenance(ctx, socket, journal)
}

func TestRoutingProvenanceCapabilityChecksLiveImportAndIdentity(t *testing.T) {
	directory := filepath.Join(t.TempDir(), "routing")
	if err := os.Mkdir(directory, 0750); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(directory, 0750); err != nil {
		t.Fatal(err)
	}
	journal := filepath.Join(directory, "journal")
	writeRotationJournal(t, journal, "")
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	admission := admissionPath(t)
	supervisor, err := startAdmissionSupervisor(admission, "fixture-node", exampleDir(t), Limits{Events: 2, Bytes: 8192})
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
	worker, stopWorker := context.WithCancel(t.Context())
	defer stopWorker()
	workerDone := make(chan struct{})
	metrics := &routingReplayMetrics{path: journal, uid: uid, gid: gid, worker: worker, workerDone: workerDone}
	socket := filepath.Join(filepath.Dir(admission), "metrics.sock")
	server, listener, err := supervisor.metricsEndpoint(socket, false, EVIConfig{})
	if err != nil {
		t.Fatal(err)
	}
	serveJournalCapabilityFixture(t, server, listener)
	request := func(status int) string {
		t.Helper()
		transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "unix", socket)
		}, DisableKeepAlives: true}
		client := &http.Client{Transport: transport, Timeout: time.Second}
		response, err := client.Get("http://localhost" + routingProvenanceCapabilityRoute)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		body, err := io.ReadAll(response.Body)
		if err != nil || response.StatusCode != status || response.Header.Get("Cache-Control") != "no-store" {
			t.Fatalf("capability status=%d body=%q error=%v", response.StatusCode, body, err)
		}
		if status == http.StatusOK && response.Header.Get("Content-Type") != journalFrameContentType {
			t.Fatalf("capability type=%q", response.Header.Get("Content-Type"))
		}
		return string(body)
	}
	request(http.StatusServiceUnavailable)
	supervisor.mu.Lock()
	supervisor.routing = metrics
	supervisor.mu.Unlock()
	request(http.StatusServiceUnavailable) // Configured, but import has not run.
	observe := func(importErr error) routingJournalProof {
		t.Helper()
		file, proof, err := openRoutingProvenanceJournal(journal, uid, gid)
		if err != nil {
			t.Fatal(err)
		}
		defer file.Close()
		metrics.journal.observePass(journal, uid, gid, journalCursor{}, false, importErr, proof)
		return proof
	}
	proof := observe(nil)
	if body := request(http.StatusOK); body != routingJournalCapability("r2", proof) {
		t.Fatalf("unexpected capability body: %q", body)
	}
	if err := verifyRoutingFixture(t, socket, journal); err != nil {
		t.Fatalf("matching healthy import rejected: %v", err)
	}
	r3Context, cancelR3 := context.WithTimeout(t.Context(), time.Second)
	defer cancelR3()
	if err := VerifyActiveRoutingEvaluation(r3Context, socket, journal); err != nil {
		t.Fatalf("matching r3 import rejected: %v", err)
	}
	r4Context, cancelR4 := context.WithTimeout(t.Context(), time.Second)
	defer cancelR4()
	if err := VerifyActiveRoutingRelayAffinity(r4Context, socket, journal); err != nil {
		t.Fatalf("matching r4 import rejected: %v", err)
	}
	verifyCodecs := func(path string) error {
		ctx, cancel := context.WithTimeout(t.Context(), time.Second)
		defer cancel()
		return VerifyActiveMediaCodecs(ctx, socket, path)
	}
	if err := verifyCodecs(journal); err != nil {
		t.Fatalf("matching m3 import rejected: %v", err)
	}
	verifyRefusal := func(path string) error {
		ctx, cancel := context.WithTimeout(t.Context(), time.Second)
		defer cancel()
		return VerifyActiveMediaRefusal(ctx, socket, path)
	}
	if err := verifyRefusal(journal); err != nil {
		t.Fatalf("matching mf1 import rejected: %v", err)
	}
	socketLink := socket + "-link"
	if err := os.Symlink(socket, socketLink); err != nil {
		t.Fatal(err)
	}
	if err := verifyRoutingFixture(t, socketLink, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("socket via symlink accepted: %v", err)
	}
	metrics.journal.mu.Lock()
	metrics.journal.checked = time.Now().Add(-journalMetricsStaleAfter - time.Second)
	metrics.journal.mu.Unlock()
	request(http.StatusServiceUnavailable)
	if err := VerifyActiveRoutingEvaluation(r3Context, socket, journal); err == nil {
		t.Fatal("r3 evaluation accepted a stale import")
	}
	if err := verifyCodecs(journal); err == nil || errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("m3 media codec verification did not reject the stale import explicitly: %v", err)
	}
	if err := verifyRefusal(journal); err == nil || errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("mf1 verification did not reject the stale import explicitly: %v", err)
	}
	observe(ErrFull)
	request(http.StatusServiceUnavailable)
	observe(nil)
	writeRotationJournal(t, journal, "partial line")
	request(http.StatusServiceUnavailable)
	if err := verifyRoutingFixture(t, socket, journal); err == nil {
		t.Fatal("partial journal accepted")
	}
	writeRotationJournal(t, journal, "")
	other := filepath.Join(filepath.Dir(journal), "other")
	writeRotationJournal(t, other, "")
	if err := verifyRoutingFixture(t, socket, other); err == nil {
		t.Fatal("different inode accepted")
	}
	if err := verifyCodecs(other); !errors.Is(err, ErrInvalid) {
		t.Fatalf("m3 media codec verification did not reject the different inode: %v", err)
	}
	if err := verifyRefusal(other); !errors.Is(err, ErrInvalid) {
		t.Fatalf("mf1 verification did not reject the different inode: %v", err)
	}
	if err := os.Chmod(journal, 0600); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
	if err := os.Chmod(journal, 0640); err != nil {
		t.Fatal(err)
	}
	if err := os.Link(journal, other+"-link"); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
	if err := os.Remove(other + "-link"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := openRoutingProvenanceJournal(journal, uid+1, gid); err == nil {
		t.Fatal("incorrect publisher UID accepted")
	}
	if _, _, err := openRoutingProvenanceJournal(journal, uid, gid+1); err == nil {
		t.Fatal("incorrect group accepted")
	}
	if err := os.Chmod(filepath.Dir(journal), 0770); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
	if err := os.Chmod(filepath.Dir(journal), 0750); err != nil {
		t.Fatal(err)
	}
	// Rotation must not inherit a healthy sample from the previous inode.
	if err := os.Rename(journal, journal+"-previous"); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
	writeRotationJournal(t, journal, "")
	request(http.StatusServiceUnavailable)
	observe(nil)
	request(http.StatusOK)
	// Moving the same inode into a replacement directory also invalidates proof.
	oldDirectory := directory + "-old"
	if err := os.Rename(directory, oldDirectory); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(directory, 0750); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(directory, 0750); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(filepath.Join(oldDirectory, "journal"), journal); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
	observe(nil)
	request(http.StatusOK)
	close(workerDone)
	request(http.StatusServiceUnavailable)
	stopWorker()
	request(http.StatusServiceUnavailable)
	ctx, cancel := context.WithTimeout(t.Context(), admissionIOTimeout)
	defer cancel()
	if err := supervisor.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	request(http.StatusServiceUnavailable)
}

func TestRoutingProvenanceVerifierRejectsOldMalformedAndChangedResponses(t *testing.T) {
	journal := rotationFixture(t)
	writeRotationJournal(t, journal, "")
	info, err := os.Lstat(journal)
	if err != nil {
		t.Fatal(err)
	}
	proof, err := routingJournalFileProof(journal, info)
	if err != nil {
		t.Fatal(err)
	}
	expected := routingJournalCapability("r2", proof)
	for _, fixture := range []struct {
		name                     string
		status                   int
		body, contentType, cache string
	}{
		{"old", http.StatusNotFound, "", journalFrameContentType, "no-store"},
		{"redirect", http.StatusFound, expected, journalFrameContentType, "no-store"},
		{"prefix only", http.StatusOK, expected[:len(expected)-1], journalFrameContentType, "no-store"},
		{"oversized", http.StatusOK, expected + strings.Repeat("x", 512), journalFrameContentType, "no-store"},
		{"wrong type", http.StatusOK, expected, "application/json", "no-store"},
		{"cacheable", http.StatusOK, expected, journalFrameContentType, ""},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			socket := filepath.Join(filepath.Dir(admissionPath(t)), "fixture.sock")
			listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socket, Net: "unix"})
			if err != nil {
				t.Fatal(err)
			}
			server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path != routingProvenanceCapabilityRoute {
					t.Error("unexpected request path")
				}
				w.Header().Set("Content-Type", fixture.contentType)
				w.Header().Set("Cache-Control", fixture.cache)
				w.Header().Set("Location", "/unexpected")
				w.WriteHeader(fixture.status)
				_, _ = io.WriteString(w, fixture.body)
			})}
			serveJournalCapabilityFixture(t, server, listener)
			if err := verifyRoutingFixture(t, socket, journal); !errors.Is(err, ErrInvalid) {
				t.Fatalf("invalid response accepted: %v", err)
			}
		})
	}
	socket := filepath.Join(filepath.Dir(admissionPath(t)), "replace.sock")
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socket, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		if err := os.Rename(journal, journal+"-old"); err != nil {
			t.Error(err)
			return
		}
		if err := os.WriteFile(journal, nil, 0640); err != nil {
			t.Error(err)
			return
		}
		if err := os.Chmod(journal, 0640); err != nil {
			t.Error(err)
			return
		}
		w.Header().Set("Content-Type", journalFrameContentType)
		w.Header().Set("Cache-Control", "no-store")
		_, _ = io.WriteString(w, expected)
	})}
	serveJournalCapabilityFixture(t, server, listener)
	if err := verifyRoutingFixture(t, socket, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("replaced inode accepted: %v", err)
	}
	link := journal + "-link"
	if err := os.Symlink(journal, link); err != nil {
		t.Fatal(err)
	}
	if err := verifyRoutingFixture(t, socket, link); err == nil {
		t.Fatal("symlink accepted")
	}
}

func TestRoutingEvaluationRejectsAnR2Response(t *testing.T) {
	journal := rotationFixture(t)
	writeRotationJournal(t, journal, "")
	info, err := os.Lstat(journal)
	if err != nil {
		t.Fatal(err)
	}
	proof, err := routingJournalFileProof(journal, info)
	if err != nil {
		t.Fatal(err)
	}
	socket := filepath.Join(filepath.Dir(admissionPath(t)), "r3.sock")
	listener, err := net.ListenUnix("unix", &net.UnixAddr{Name: socket, Net: "unix"})
	if err != nil {
		t.Fatal(err)
	}
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != routingEvaluationCapabilityRoute {
			t.Error("r3 verifier did not request the evaluation endpoint")
		}
		w.Header().Set("Content-Type", journalFrameContentType)
		w.Header().Set("Cache-Control", "no-store")
		_, _ = io.WriteString(w, routingJournalCapability("r2", proof))
	})}
	serveJournalCapabilityFixture(t, server, listener)
	ctx, cancel := context.WithTimeout(t.Context(), time.Second)
	defer cancel()
	if err := VerifyActiveRoutingEvaluation(ctx, socket, journal); !errors.Is(err, ErrInvalid) {
		t.Fatalf("r2 proof accepted for r3: %v", err)
	}
}

func TestRoutingProvenanceAfterSealedSuccessorIsActuallyRead(t *testing.T) {
	for _, empty := range []bool{false, true} {
		name := "invalid then valid"
		if empty {
			name = "empty successor"
		}
		t.Run(name, func(t *testing.T) {
			journal := rotationFixture(t)
			uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
			first := "r1|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
				"|1|1800000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0\n"
			writeRotationJournal(t, journal+".sealed", first)
			successor := "malformed routing row\n"
			if empty {
				successor = ""
			}
			writeRotationJournal(t, journal, successor)
			state := exampleDir(t)
			spool, err := Open(state, Limits{Events: 8, Bytes: 64 << 10})
			if err != nil {
				t.Fatal(err)
			}
			defer func() {
				if err := spool.Close(); err != nil {
					t.Error(err)
				}
			}()
			admission := admissionPath(t)
			supervisor, err := startAdmissionSupervisor(admission, "fixture-node", exampleDir(t), Limits{Events: 2, Bytes: 8192})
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
			worker, cancel := context.WithCancel(t.Context())
			defer cancel()
			metrics := &routingReplayMetrics{path: journal, uid: uid, gid: gid, worker: worker, workerDone: make(chan struct{})}
			supervisor.routing = metrics
			socket := filepath.Join(filepath.Dir(admission), "metrics.sock")
			server, listener, err := supervisor.metricsEndpoint(socket, false, EVIConfig{})
			if err != nil {
				t.Fatal(err)
			}
			serveJournalCapabilityFixture(t, server, listener)
			var cursor journalCursor
			// Execute the production replay pass directly so no wall-clock scheduling
			// window can hide an incorrect advertisement between handoff and import.
			pass := func() error {
				return replayJournalPass(worker, journal, state, "fixture-node", uid, gid, &cursor, spool, &metrics.journal, parseRoutingLine, "routing")
			}
			if err := pass(); err != nil {
				t.Fatalf("sealed predecessor: %v", err)
			}
			file, active, err := openJournal(journal, uid, gid)
			if err != nil {
				t.Fatal(err)
			}
			file.Close()
			if !cursor.matches(active) || cursor.Offset != 0 || !metrics.journal.up {
				t.Fatalf("expected healthy predecessor handoff: %+v", cursor)
			}
			if err := verifyRoutingFixture(t, socket, journal); !errors.Is(err, ErrInvalid) {
				t.Fatalf("handoff advertised unread successor: %v", err)
			}
			if !empty {
				if err := pass(); !errors.Is(err, ErrInvalid) {
					t.Fatalf("malformed complete successor was accepted: %v", err)
				}
				if err := verifyRoutingFixture(t, socket, journal); !errors.Is(err, ErrInvalid) {
					t.Fatalf("malformed successor advertised capability: %v", err)
				}
				row := "r2" + strings.Replace(first[2:], "|1|1800000000|", "|2|1800000000|", 1)
				row = strings.TrimSuffix(row, "\n") + "|operator|" + strings.Repeat("ab", 32) + "\n"
				writeRotationJournal(t, journal, row)
			}
			if err := pass(); err != nil {
				t.Fatalf("valid successor: %v", err)
			}
			if err := verifyRoutingFixture(t, socket, journal); err != nil {
				t.Fatalf("actually read successor rejected: %v", err)
			}
			usage, err := spool.Usage()
			want := 2
			if empty {
				want = 1
			}
			if err != nil || usage.PendingEvents != want {
				t.Fatalf("unexpected routing replay usage: %+v (%v)", usage, err)
			}
		})
	}
}

func TestServiceRoutingR2CapabilityWithUnavailableSink(t *testing.T) {
	for _, fallback := range []bool{false, true} {
		name := "explicit"
		if fallback {
			name = "fallback"
		}
		t.Run(name, func(t *testing.T) {
			root, err := os.MkdirTemp("", "cdr-r2-")
			if err != nil {
				t.Fatal(err)
			}
			defer os.RemoveAll(root)
			for _, name := range []string{"admission", "metrics", "state", "routing-state", "evi", "journal", "routing"} {
				if err := os.Mkdir(filepath.Join(root, name), 0700); err != nil {
					t.Fatal(err)
				}
			}
			uid, gid := os.Geteuid(), os.Getegid()
			if uid == 0 {
				uid, gid = 65534, 65534
			}
			if gid == 0 {
				t.Skip("service fixture requires nonzero publisher group")
			}
			for _, name := range []string{"journal", "routing"} {
				path := filepath.Join(root, name)
				if err := os.Chmod(path, 0750); err != nil {
					t.Fatal(err)
				}
				if err := os.Chown(path, uid, gid); err != nil {
					t.Fatal(err)
				}
			}
			cdr := filepath.Join(root, "journal", "cdr")
			routing := filepath.Join(root, "routing", "routing")
			if fallback {
				routing = cdr + ".routing"
			}
			writeRotationJournal(t, cdr, "")
			row := "r2|fixture-node|" + strings.Repeat("b", 32) + "|" + strings.Repeat("a", 64) +
				"|1|1800000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0|operator|" + strings.Repeat("ab", 32) + "\n"
			writeRotationJournal(t, routing, row)
			for _, path := range []string{cdr, routing} {
				if err := os.Chown(path, uid, gid); err != nil {
					t.Fatal(err)
				}
			}
			var delivered atomic.Bool
			config := ServiceConfig{
				Node: "fixture-node", StateDir: filepath.Join(root, "state"), AdmissionSocket: filepath.Join(root, "admission", "socket"),
				MetricsSocket: filepath.Join(root, "metrics", "socket"), Limits: Limits{Events: 8, Bytes: 64 << 10},
				EVI:             EVIConfig{Socket: filepath.Join(root, "evi", "socket"), Journal: cdr, PublisherUID: uint32(uid), WriterGID: uint32(gid)},
				RoutingStateDir: filepath.Join(root, "routing-state"), RoutingSink: func(context.Context, Event) error {
					delivered.Store(true)
					return errors.New("fixture delivery unavailable")
				},
			}
			if !fallback {
				config.RoutingJournal = routing
			}
			ctx, cancel := context.WithCancel(t.Context())
			done := make(chan error, 1)
			go func() { done <- Run(ctx, config, func(context.Context, Event) error { return nil }) }()
			defer func() {
				cancel()
				select {
				case err := <-done:
					if err != nil {
						t.Error(err)
					}
				case <-time.After(stopDeadline):
					t.Error("service did not stop")
				}
				if err := verifyRoutingFixture(t, config.MetricsSocket, routing); err == nil {
					t.Error("stopped service advertised r2")
				}
			}()
			deadline := time.Now().Add(7 * time.Second)
			for time.Now().Before(deadline) {
				if delivered.Load() && verifyRoutingFixture(t, config.MetricsSocket, routing) == nil {
					return
				}
				time.Sleep(20 * time.Millisecond)
			}
			t.Fatal("r2 import not confirmed independently of delivery")
		})
	}
}
