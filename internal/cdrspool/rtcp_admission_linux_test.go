//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"errors"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func rtcpAdmissionProof(t *testing.T, ctx context.Context, store rtcpObservationStore) (string, context.CancelFunc, <-chan error) {
	t.Helper()
	dir, err := os.MkdirTemp("", "rtcp-proof-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Remove(dir) })
	ctx, cancel := context.WithCancel(ctx)
	path := filepath.Join(dir, "rtcp.sock")
	done := make(chan error, 1)
	go func() { done <- ServeRTCPAdmission(ctx, path, "fixture-node", 271, store); close(done) }()
	t.Cleanup(func() {
		cancel()
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(time.Second):
			t.Error("RTCP admission did not stop")
		}
	})
	waitRTCPReady(t, path)
	return path, cancel, done
}

func waitRTCPReady(t *testing.T, path string) {
	t.Helper()
	deadline := time.Now().Add(3 * time.Second)
	for time.Now().Before(deadline) {
		if state, err := os.Stat(path); err == nil && state.Mode().Perm() == 0600 {
			return
		}
		time.Sleep(time.Millisecond)
	}
	t.Fatal("RTCP admission socket did not appear")
}

func rtcpAdmissionCommandProof(t *testing.T, binary, schema string, extra ...string) string {
	t.Helper()
	dir, err := os.MkdirTemp("", "rtcp-cli-")
	if err != nil {
		t.Fatal(err)
	}
	path, credentials := filepath.Join(dir, "rtcp.sock"), filepath.Join(dir, "dsn")
	t.Cleanup(func() { _ = os.Remove(credentials); _ = os.Remove(dir) })
	dsn := "host=" + os.Getenv("LUMINOR_LAB_CDR_PG_SOCKET") +
		" dbname=postgres user=postgres sslmode=disable options='-c role=luminor_cdr_writer'"
	if err := os.WriteFile(credentials, []byte(dsn), 0600); err != nil {
		t.Fatal(err)
	}
	args := []string{"serve-rtcp", "--socket", path, "--node", "fixture-node",
		"--capture-id", "271", "--db-schema", schema, "--db-url-file", credentials}
	command := exec.Command(binary, append(args, extra...)...)
	if err := command.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- command.Wait() }()
	t.Cleanup(func() {
		_ = command.Process.Signal(syscall.SIGTERM)
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(2 * time.Second):
			_ = command.Process.Kill()
			<-done
			t.Error("RTCP admission command did not stop")
		}
	})
	waitRTCPReady(t, path)
	return path
}

func rtcpDial(t *testing.T, path string) *net.UnixConn {
	t.Helper()
	conn, err := net.DialUnix("unixpacket", nil, &net.UnixAddr{Name: path, Net: "unixpacket"})
	if err != nil {
		t.Fatal(err)
	}
	if err := conn.SetDeadline(time.Now().Add(2 * time.Second)); err != nil {
		conn.Close()
		t.Fatal(err)
	}
	return conn
}

func rtcpExchange(t *testing.T, path string, raw, ancillary []byte, abandon bool) string {
	t.Helper()
	conn := rtcpDial(t, path)
	defer conn.Close()
	if n, _, err := conn.WriteMsgUnix(raw, ancillary, nil); err != nil || n != len(raw) {
		t.Fatalf("send RTCP frame: %v", err)
	}
	if abandon {
		return ""
	}
	var reply [64]byte
	n, err := conn.Read(reply[:])
	if err != nil {
		t.Fatal(err)
	}
	return string(reply[:n])
}

func TestRTCPAdmissionBoundsAndShutdown(t *testing.T) {
	store := func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval) error {
		t.Error("bad input reached the store")
		return nil
	}
	path, cancel, done := rtcpAdmissionProof(t, context.Background(), store)
	if reply := rtcpExchange(t, path, bytes.Repeat([]byte{' '}, maxEventBytes+1), nil, false); reply != rtcpRejected {
		t.Fatalf("oversized frame result: %q", reply)
	}
	if reply := rtcpExchange(t, path, []byte("{}"), nil, false); reply != rtcpRejected {
		t.Fatalf("invalid frame result: %q", reply)
	}
	conn := rtcpDial(t, path)
	defer conn.Close()
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("shutdown left an idle connection open")
	}
}

func TestRTCPAdmissionRejectsInvalidNodeBeforeBinding(t *testing.T) {
	path := filepath.Join(t.TempDir(), "rtcp.sock")
	store := func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval) error { return nil }
	for _, node := range []string{"with space", "_prefix", strings.Repeat("a", 65)} {
		err := ServeRTCPAdmission(context.Background(), path, node, 271, store)
		if !errors.Is(err, ErrInvalid) {
			t.Fatalf("invalid node accepted: %v", err)
		}
		if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
			t.Fatal("invalid configuration created a socket")
		}
	}
}

func verifyRTCPAdmissionCancellation(t *testing.T, raw []byte) {
	t.Helper()
	entered := make(chan struct{})
	store := func(ctx context.Context, _ mediatrace.RTCPObservation, _ []mediatrace.RTCPAttemptInterval) error {
		close(entered)
		<-ctx.Done()
		return ctx.Err()
	}
	path, cancel, done := rtcpAdmissionProof(t, context.Background(), store)
	conn := rtcpDial(t, path)
	defer conn.Close()
	if _, err := conn.Write(raw); err != nil {
		t.Fatal(err)
	}
	select {
	case <-entered:
	case <-time.After(time.Second):
		t.Fatal("accepted frame did not reach the sink")
	}
	cancel()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(time.Second):
		t.Fatal("cancellation did not stop the accepted sink operation")
	}
}
