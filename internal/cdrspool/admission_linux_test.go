//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"testing"
	"time"
)

func admissionPath(t *testing.T) string {
	t.Helper()
	dir, err := os.MkdirTemp("/tmp", "luminor-cdr-admit.")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	return filepath.Join(dir, "events.sock")
}

func openAdmissionEndpoint(t *testing.T, path string) *admissionEndpoint {
	t.Helper()
	endpoint, err := listenAdmission(path, "sbc-a")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { stopAdmission(t, endpoint) })
	return endpoint
}

func stopAdmission(t *testing.T, endpoint *admissionEndpoint) {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
	defer cancel()
	if err := endpoint.shutdown(ctx); err != nil {
		t.Error(err)
	}
}

func admissionEvent(endpoint *admissionEndpoint) Event {
	event := eventExample(1)
	event.Identity.Node = endpoint.node
	event.Identity.Boot = endpoint.generation
	return event
}

func admissionPacket(t *testing.T, event Event) ([]byte, []byte) {
	t.Helper()
	_, record, err := encode(event)
	if err != nil {
		t.Fatal(err)
	}
	return record[sha256.Size:], record
}

func tryAdmission(t *testing.T, endpoint *admissionEndpoint, spool *Spool, packet []byte, abandon bool) error {
	t.Helper()
	return exchangeAdmission(t, endpoint.listener, func() error { return endpoint.admitNext(spool) }, packet, abandon)
}

func exchangeAdmission(t *testing.T, listener *net.UnixListener, serve func() error, packet []byte, abandon bool) error {
	t.Helper()
	deadline := time.Now().Add(admissionIOTimeout)
	if err := listener.SetDeadline(deadline); err != nil {
		t.Fatal(err)
	}
	producer, err := net.DialUnix("unixpacket", nil, listener.Addr().(*net.UnixAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer producer.Close()
	if err := producer.SetDeadline(deadline); err != nil {
		t.Fatal(err)
	}
	if n, err := producer.Write(packet); err != nil || n != len(packet) {
		t.Fatalf("producer write: %d bytes, %v", n, err)
	}
	if abandon {
		// On Linux the queued request survives producer close. Closing before
		// the collector runs makes the loss of the reply deterministic.
		if err := producer.Close(); err != nil {
			t.Fatal(err)
		}
		return serve()
	}

	err = serve()
	var reply [64]byte
	n, receiveErr := producer.Read(reply[:])
	if err != nil {
		if n != 0 || !errors.Is(receiveErr, io.EOF) {
			t.Fatalf("failed admission returned %q or read error %v; collector error %v", reply[:n], receiveErr, err)
		}
		return err
	}
	if receiveErr != nil || string(reply[:n]) != admissionAck {
		t.Fatalf("durable admission reply = %q, %v", reply[:n], receiveErr)
	}
	return nil
}

func checkAdmissionRecord(t *testing.T, path string, event Event, record []byte) {
	t.Helper()
	got, err := os.ReadFile(filepath.Join(path, eventName(event.Identity)))
	if err != nil || !bytes.Equal(got, record) {
		t.Fatalf("unexpected durable record for acknowledged event: %v", err)
	}
}

func TestUnixAdmissionRequiresDurableQueue(t *testing.T) {
	endpoint := openAdmissionEndpoint(t, admissionPath(t))
	path := exampleDir(t)
	limits := Limits{Events: 1, Bytes: 4096}
	spool := openExample(t, path, limits)
	event := admissionEvent(endpoint)
	packet, record := admissionPacket(t, event)

	blocker := filepath.Join(path, staged)
	if err := os.WriteFile(blocker, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if err := tryAdmission(t, endpoint, spool, packet, false); !errors.Is(err, os.ErrExist) {
		t.Fatalf("expected an actual exclusive stage open failure, got %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("failed admission unexpectedly published an event: %v", err)
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}

	spool = openExample(t, path, limits)
	oversized := bytes.Repeat([]byte{' '}, maxEventBytes+1)
	for _, invalid := range [][]byte{oversized, append([]byte{' '}, packet...)} {
		if err := tryAdmission(t, endpoint, spool, invalid, false); !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid admission = %v", err)
		}
	}
	if err := tryAdmission(t, endpoint, spool, packet, false); err != nil {
		t.Fatal(err)
	}
	checkAdmissionRecord(t, path, event, record)
	conflicting := event
	conflicting.CDR = json.RawMessage(`{"response":404}`)
	conflictPacket, _ := admissionPacket(t, conflicting)
	if err := tryAdmission(t, endpoint, spool, conflictPacket, false); !errors.Is(err, ErrConflict) {
		t.Fatalf("conflicting admission = %v", err)
	}
	checkAdmissionRecord(t, path, event, record)

	next := event
	next.Identity.Sequence++
	nextPacket, _ := admissionPacket(t, next)
	if err := tryAdmission(t, endpoint, spool, nextPacket, false); !errors.Is(err, ErrFull) {
		t.Fatalf("admission with a full queue = %v", err)
	}

	producer, err := net.DialUnix("unixpacket", nil, endpoint.listener.Addr().(*net.UnixAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer producer.Close()
	accepted, err := endpoint.accept()
	if err != nil {
		t.Fatal(err)
	}
	if err := accepted.Close(); err != nil {
		t.Fatal(err)
	}
	if err := endpoint.serveAccepted(accepted, spool); !errors.Is(err, net.ErrClosed) {
		t.Fatalf("admission on closed accepted connection = %v", err)
	}

	want := admissionCounts{
		admissionRejected: 3, admissionReceiveError: 1, admissionQueueFull: 1,
		admissionPersistError: 1, admissionAckSent: 1,
	}
	if got := endpoint.counters.snapshot(); got != want {
		t.Fatalf("admission snapshot = %v, want %v", got, want)
	}
}

func TestUnixAdmissionReplaysAfterLostProducerAck(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	endpoint := openAdmissionEndpoint(t, admissionPath(t))
	path := exampleDir(t)
	limits := Limits{Events: 1, Bytes: 4096}
	spool := openExample(t, path, limits)
	event := admissionEvent(endpoint)
	packet, record := admissionPacket(t, event)

	if err := tryAdmission(t, endpoint, spool, packet, true); !errors.Is(err, syscall.EPIPE) && !errors.Is(err, syscall.ECONNRESET) {
		t.Fatalf("expected reply write failure after producer disconnect, got %v", err)
	}
	if got, want := endpoint.counters.snapshot(), (admissionCounts{admissionAckError: 1}); got != want {
		t.Fatalf("snapshot after ACK write failure = %v, want %v", got, want)
	}
	checkAdmissionRecord(t, path, event, record)
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}
	spool = openExample(t, path, limits)
	if err := tryAdmission(t, endpoint, spool, packet, false); err != nil {
		t.Fatal(err)
	}
	checkAdmissionRecord(t, path, event, record)

	sink := PostgresSink(pool, schema)
	if err := spool.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("expected the accepted event to be drained after commit: %v", err)
	}
	if err := tryAdmission(t, endpoint, spool, packet, false); err != nil {
		t.Fatal(err)
	}
	if err := spool.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
}

func TestUnixAdmissionRejectsStreamListener(t *testing.T) {
	addr := &net.UnixAddr{Name: admissionPath(t), Net: "unix"}
	listener, err := net.ListenUnix("unix", addr)
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	endpoint := &admissionEndpoint{listener: listener, counters: new(admissionCounters)}
	path := exampleDir(t)
	spool := openExample(t, path, Limits{Events: 1, Bytes: 4096})

	producer, err := net.DialUnix("unix", nil, listener.Addr().(*net.UnixAddr))
	if err != nil {
		t.Fatal(err)
	}
	defer producer.Close()
	if err := producer.SetReadDeadline(time.Now().Add(admissionIOTimeout)); err != nil {
		t.Fatal(err)
	}
	if err := endpoint.admitNext(spool); !errors.Is(err, errAdmissionSocketType) {
		t.Fatalf("stream admission = %v", err)
	}
	var reply [64]byte
	if n, err := producer.Read(reply[:]); n != 0 || !errors.Is(err, io.EOF) {
		t.Fatalf("stream received %q, %v", reply[:n], err)
	}
}

func TestUnixAdmissionRejectsTruncatedControl(t *testing.T) {
	endpoint := openAdmissionEndpoint(t, admissionPath(t))
	path := exampleDir(t)
	spool := openExample(t, path, Limits{Events: 1, Bytes: 4096})
	event := admissionEvent(endpoint)
	packet, _ := admissionPacket(t, event)

	// Linux inherits SO_PASSCRED on accept and supplies metadata that the
	// packet handler intentionally has no ancillary buffer to receive.
	raw, err := endpoint.listener.SyscallConn()
	if err != nil {
		t.Fatal(err)
	}
	var optionErr error
	if err := raw.Control(func(fd uintptr) {
		optionErr = syscall.SetsockoptInt(int(fd), syscall.SOL_SOCKET, syscall.SO_PASSCRED, 1)
	}); err != nil {
		t.Fatal(err)
	}
	if optionErr != nil {
		t.Fatal(optionErr)
	}
	if err := tryAdmission(t, endpoint, spool, packet, false); !errors.Is(err, ErrInvalid) {
		t.Fatalf("admission with truncated kernel credentials = %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("request with truncated control reached the queue: %v", err)
	}
}

func TestUnixAdmissionRejectsDifferentUID(t *testing.T) {
	if os.Getenv("LUMINOR_LAB_CDR_UID_PROOF") != "1" {
		t.Skip("requires opt-in in a disposable Linux container")
	}
	if _, err := os.Stat("/.dockerenv"); err != nil || os.Geteuid() != 0 {
		t.Fatal("requires root in a disposable Docker container to start a process with a different UID")
	}

	endpoint := openAdmissionEndpoint(t, admissionPath(t))
	listener := endpoint.listener
	socketPath := listener.Addr().(*net.UnixAddr).Name
	// Allow this synthetic peer to connect so that the test exercises SO_PEERCRED.
	if err := os.Chmod(filepath.Dir(socketPath), 0711); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(socketPath, 0622); err != nil {
		t.Fatal(err)
	}
	spool := openExample(t, exampleDir(t), Limits{Events: 1, Bytes: 4096})

	ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
	defer cancel()
	if err := listener.SetDeadline(time.Now().Add(admissionIOTimeout)); err != nil {
		t.Fatal(err)
	}
	peer := exec.CommandContext(ctx, "python3", "-c", `
import os, socket, sys
assert os.geteuid() == 65534
with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as s:
    s.settimeout(3)
    s.connect(sys.argv[1])
    assert s.recv(64) == b""
`, socketPath)
	peer.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: 65534, Gid: 65534}}
	if err := peer.Start(); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if peer.ProcessState == nil {
			cancel()
			peer.Wait()
		}
	}()
	if err := endpoint.admitNext(spool); !errors.Is(err, errAdmissionProducerUID) {
		t.Fatalf("different UID admission = %v", err)
	}
	if err := peer.Wait(); err != nil {
		t.Fatal(err)
	}
}

func TestUnixAdmissionBindsIdentityToEndpointExecution(t *testing.T) {
	socket := admissionPath(t)
	first := openAdmissionEndpoint(t, socket)
	path := exampleDir(t)
	spool := openExample(t, path, Limits{Events: 2, Bytes: 8192})
	firstEvent := admissionEvent(first)
	firstPacket, firstRecord := admissionPacket(t, firstEvent)
	if err := tryAdmission(t, first, spool, firstPacket, false); err != nil {
		t.Fatal(err)
	}
	stopAdmission(t, first)

	second := openAdmissionEndpoint(t, socket)
	secondEvent := admissionEvent(second)
	if firstEvent.Identity.Node != secondEvent.Identity.Node || firstEvent.Identity.Boot == secondEvent.Identity.Boot ||
		firstEvent.Identity.Call != secondEvent.Identity.Call || firstEvent.Identity.Sequence != secondEvent.Identity.Sequence {
		t.Fatal("expected a new execution generation under the same node and call identity")
	}
	if err := tryAdmission(t, second, spool, firstPacket, false); !errors.Is(err, errAdmissionIdentity) {
		t.Fatalf("stale generation on the new endpoint = %v", err)
	}
	wrongNode := secondEvent
	wrongNode.Identity.Node = "sbc-b"
	wrongNodePacket, _ := admissionPacket(t, wrongNode)
	if err := tryAdmission(t, second, spool, wrongNodePacket, false); !errors.Is(err, errAdmissionIdentity) {
		t.Fatalf("different node on the endpoint = %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, eventName(wrongNode.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("different node reached the durable queue: %v", err)
	}

	secondPacket, secondRecord := admissionPacket(t, secondEvent)
	if err := tryAdmission(t, second, spool, secondPacket, false); err != nil {
		t.Fatal(err)
	}
	checkAdmissionRecord(t, path, firstEvent, firstRecord)
	checkAdmissionRecord(t, path, secondEvent, secondRecord)
	t.Run("PostgreSQL", func(t *testing.T) {
		ctx, pool, schema := postgresExample(t)
		sink := PostgresSink(pool, schema)
		if err := spool.Replay(ctx, sink); err != nil {
			t.Fatal(err)
		}
		expectPostgresEvents(t, ctx, pool, schema, firstEvent, secondEvent)
		if err := tryAdmission(t, second, spool, secondPacket, false); err != nil {
			t.Fatal(err)
		}
		if err := spool.Replay(ctx, sink); err != nil {
			t.Fatal(err)
		}
		expectPostgresEvents(t, ctx, pool, schema, firstEvent, secondEvent)
	})
}

func TestUnixAdmissionDrainsAcceptedConnectionsOnShutdown(t *testing.T) {
	socket := admissionPath(t)
	endpoint := openAdmissionEndpoint(t, socket)
	deadline := time.Now().Add(admissionIOTimeout)
	if err := endpoint.listener.SetDeadline(deadline); err != nil {
		t.Fatal(err)
	}
	dial := func() *net.UnixConn {
		producer, err := net.DialUnix("unixpacket", nil, endpoint.listener.Addr().(*net.UnixAddr))
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { producer.Close() })
		if err := producer.SetDeadline(deadline); err != nil {
			t.Fatal(err)
		}
		return producer
	}
	path := exampleDir(t)
	limits := Limits{Events: 2, Bytes: 8192}
	spool := openExample(t, path, limits)
	type accepted struct {
		producer *net.UnixConn
		received chan error
		event    Event
	}
	calls := make([]accepted, 0, 2)
	for seq := uint64(1); seq <= 2; seq++ {
		producer := dial()
		collector, err := endpoint.accept()
		if err != nil {
			t.Fatal(err)
		}
		event := admissionEvent(endpoint)
		event.Identity.Sequence = seq
		received := make(chan error, 1)
		go func() { received <- endpoint.serveAccepted(collector, spool) }()
		calls = append(calls, accepted{producer: producer, received: received, event: event})
	}
	// This connection reached the kernel backlog; no worker has accepted it.
	queued := dial()
	canceled, cancel := context.WithCancel(context.Background())
	cancel()
	if err := endpoint.shutdown(canceled); !errors.Is(err, context.Canceled) {
		t.Fatalf("shutdown with two accepted requests = %v", err)
	}
	if conn, err := net.DialUnix("unixpacket", nil, &net.UnixAddr{Name: socket, Net: "unixpacket"}); err == nil {
		conn.Close()
		t.Fatal("new producer connected after shutdown began")
	}
	if err := endpoint.admitNext(spool); !errors.Is(err, net.ErrClosed) {
		t.Fatalf("admission after shutdown began = %v", err)
	}
	var reply [64]byte
	if n, err := queued.Read(reply[:]); n != 0 || !(errors.Is(err, io.EOF) || errors.Is(err, syscall.ECONNRESET)) {
		t.Fatalf("queued producer received %q, %v", reply[:n], err)
	}

	shutdownCtx, finish := context.WithDeadline(context.Background(), deadline)
	defer finish()
	waiters := make(chan error, 2)
	for range cap(waiters) {
		go func() { waiters <- endpoint.shutdown(shutdownCtx) }()
	}
	for index, call := range calls {
		packet, record := admissionPacket(t, call.event)
		if n, err := call.producer.Write(packet); err != nil || n != len(packet) {
			t.Fatalf("producer write during drain = %d, %v", n, err)
		}
		if n, err := call.producer.Read(reply[:]); err != nil || string(reply[:n]) != admissionAck {
			t.Fatalf("producer read during drain = %q, %v", reply[:n], err)
		}
		if err := <-call.received; err != nil {
			t.Fatal(err)
		}
		checkAdmissionRecord(t, path, call.event, record)
		if index == 0 {
			if err := endpoint.shutdown(canceled); !errors.Is(err, context.Canceled) {
				t.Fatalf("shutdown completed before the second accepted request: %v", err)
			}
		}
	}
	for range cap(waiters) {
		if err := <-waiters; err != nil {
			t.Fatal(err)
		}
	}
	if err := endpoint.shutdown(canceled); err != nil {
		t.Fatalf("completed shutdown is not idempotent: %v", err)
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}
	reopened := openExample(t, path, limits)
	t.Run("PostgreSQL", func(t *testing.T) {
		ctx, pool, schema := postgresExample(t)
		sink := PostgresSink(pool, schema)
		if err := reopened.Replay(ctx, sink); err != nil {
			t.Fatal(err)
		}
		expectPostgresEvents(t, ctx, pool, schema, calls[0].event, calls[1].event)
	})
}
