//go:build linux

package cdrspool

import (
	"bufio"
	"bytes"
	"context"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func TestPostgresRTCPCaptureRecoversArchivedReports(t *testing.T) {
	proof, binary := os.Getenv("LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR"), os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY")
	if proof == "" || binary == "" {
		t.Skip("requires Linux capture and W2 admission commands with the recorded fixture")
	}
	if _, err := os.Stat(filepath.Join(proof, "windows.w2")); os.IsNotExist(err) {
		t.Skip("requires a W2 journal")
	}
	packets := readRTCPNativePackets(t, proof, "windows.hex")
	if len(packets) != 28 {
		t.Fatalf("capture contains %d packets, want 28", len(packets))
	}
	observation, err := mediatrace.DecodeRTCPHEP(packets[0], 271)
	if err != nil || observation == nil {
		t.Fatalf("cannot verify fixture timestamp: %v", err)
	}
	if age := time.Since(time.UnixMicro(observation.ObservedUS)); age < -rtcpCaptureSkew || age >= 23*time.Hour {
		t.Skip("the archive is outside the capture clock window")
	}

	ctx, pool, schema := rtcpPostgresProof(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	writer := rtcpWriterProof(t, ctx, pool, schema)
	w2Socket := rtcpAdmissionCommandProof(t, binary, schema, "--w2-journal")
	state := exampleDir(t)
	listener, err := net.ListenUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)})
	if err != nil {
		t.Fatal(err)
	}
	address := listener.LocalAddr().(*net.UDPAddr)
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}
	args := []string{"capture-rtcp", "--listen", address.String(), "--source", "127.0.0.1",
		"--capture-id", strconv.Itoa(271), "--state-dir", state, "--socket", w2Socket, "--node", "fixture-node", "--max-age", "24h"}

	table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	wait := func(wantQueued, wantStored int) {
		t.Helper()
		deadline := time.Now().Add(9 * time.Second)
		for {
			entries, err := filepath.Glob(filepath.Join(state, "*.cdr"))
			if err != nil {
				t.Fatal(err)
			}
			var stored int
			if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&stored); err != nil {
				t.Fatal(err)
			}
			if len(entries) == wantQueued && stored == wantStored {
				return
			}
			if time.Now().After(deadline) {
				t.Fatalf("capture state: queued=%d stored=%d, want queued=%d stored=%d", len(entries), stored, wantQueued, wantStored)
			}
			time.Sleep(60 * time.Millisecond)
		}
	}
	archived := filepath.Join(proof, "capture-queue")
	if entries, err := os.ReadDir(archived); err == nil {
		// Verify the actual files from the halted live collector byte for
		// byte against the independent PCAP before restarting the binary.
		exact := make(map[string][]byte, len(packets))
		for _, packet := range packets {
			event, err := rtcpCaptureEvent("fixture-node", packet)
			if err != nil {
				t.Fatal(err)
			}
			name, record, err := encode(event)
			if err != nil {
				t.Fatal(err)
			}
			exact[name] = record
		}
		if len(entries) != len(exact) {
			t.Fatalf("live queue has %d records, PCAP has %d unique packets", len(entries), len(exact))
		}
		for _, entry := range entries {
			expected, ok := exact[entry.Name()]
			if !ok || !entry.Type().IsRegular() {
				t.Fatal("unexpected record in the live queue")
			}
			raw, err := os.ReadFile(filepath.Join(archived, entry.Name()))
			if err != nil || !bytes.Equal(raw, expected) {
				t.Fatalf("queued packet differs from capture: %v", err)
			}
			if err := os.WriteFile(filepath.Join(state, entry.Name()), raw, 0600); err != nil {
				t.Fatal(err)
			}
		}
		t.Log("live queue matched all PCAP payloads byte for byte")
	} else if os.IsNotExist(err) {
		stop := startRTCPCaptureCommandProof(t, binary, args)
		source, err := net.DialUDP("udp4", &net.UDPAddr{IP: net.IPv4(127, 0, 0, 1)}, address)
		if err != nil {
			t.Fatal(err)
		}
		defer source.Close()
		for _, packet := range packets {
			if n, err := source.Write(packet); err != nil || n != len(packet) {
				t.Fatalf("send recorded HEP over UDP: bytes=%d err=%v", n, err)
			}
		}
		wait(28, 0)
		stop()
	} else {
		t.Fatal(err)
	}
	wait(28, 0)

	loadRTCPCaptureProofFacts(t, ctx, pool, writer, schema, proof)
	stop := startRTCPCaptureCommandProof(t, binary, args)
	wait(0, 20)
	stop()
	var unexpected int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table+" WHERE attempt<>2").Scan(&unexpected); err != nil || unexpected != 0 {
		t.Fatalf("capture attributed RTCP to refused attempts: %d, %v", unexpected, err)
	}
	t.Log("28 HEP datagrams survived capture restart; 20 admitted, 8 pending revisions dropped, zero rows on refused attempts")
}

func startRTCPCaptureCommandProof(t *testing.T, binary string, args []string) func() {
	t.Helper()
	command := exec.Command(binary, args...)
	output, err := command.StderrPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := command.Start(); err != nil {
		t.Fatal(err)
	}
	ready := make(chan struct{}, 1)
	done := make(chan error, 1)
	go func() {
		scanner := bufio.NewScanner(output)
		for scanner.Scan() {
			if strings.Contains(scanner.Text(), "RTCP capture ready") {
				ready <- struct{}{}
			}
		}
		done <- command.Wait()
	}()
	var stopped bool
	stop := func() {
		t.Helper()
		if stopped {
			return
		}
		stopped = true
		_ = command.Process.Signal(syscall.SIGTERM)
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(5 * time.Second):
			_ = command.Process.Kill()
			<-done
			t.Error("capture process did not stop")
		}
	}
	t.Cleanup(stop)
	select {
	case <-ready:
		return stop
	case err := <-done:
		stopped = true
		t.Fatalf("capture process exited before listening: %v", err)
	case <-time.After(5 * time.Second):
		t.Fatal("capture process did not start listening")
	}
	return stop
}

func loadRTCPCaptureProofFacts(t *testing.T, ctx context.Context, pool, writer *pgxpool.Pool, schema, dir string) {
	t.Helper()
	read := func(name string) [][]byte {
		t.Helper()
		raw, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			t.Fatal(err)
		}
		lines, complete := bytes.CutSuffix(raw, []byte{'\n'})
		if !complete {
			t.Fatalf("incomplete %s journal", name)
		}
		return bytes.Split(lines, []byte{'\n'})
	}
	writeW2 := RTCPWindowSink(writer, schema)
	for _, line := range read("windows.w2") {
		event, err := parseRTCPWindowEvent(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := writeW2(ctx, event); err != nil {
			t.Fatal(err)
		}
	}
	media := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	for _, line := range read("routing") {
		if !bytes.HasPrefix(line, []byte("m1|")) && !bytes.HasPrefix(line, []byte("m2|")) {
			continue
		}
		event, err := parseMediaAttemptLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := persistMediaAttempt(ctx, pool, media, event); err != nil {
			t.Fatal(err)
		}
	}
	saveCDR := PostgresSink(pool, schema)
	for _, line := range read("journal") {
		event, err := parseJournalLine(line, "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := saveCDR(ctx, event); err != nil {
			t.Fatal(err)
		}
	}
}

// TestPostgresRTCPUnixSystemdSeed loads the captured OpenSIPS facts into the
// disposable Unix-only cluster used by the systemd lab. The units, rather
// than this test binary, own the capture queue and admission socket.
func TestPostgresRTCPUnixSystemdSeed(t *testing.T) {
	dir := os.Getenv("LUMINOR_LAB_RTCP_SYSTEMD_FIXTURE")
	if dir == "" {
		t.Skip("requires the isolated systemd fixture")
	}
	ctx, pool := postgresProofPool(t, os.Getenv("LUMINOR_LAB_CDR_PG_SOCKET"))
	var rows int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.call_media_rtcp_window").Scan(&rows); err != nil || rows != 0 {
		t.Fatalf("expected a fresh W2 proof schema, got %d: %v", rows, err)
	}
	loadRTCPCaptureProofFacts(t, ctx, pool, pool, "luminor", dir)
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.call_media_rtcp_window").Scan(&rows); err != nil || rows != 8 {
		t.Fatalf("expected 8 engine receipts, got %d: %v", rows, err)
	}
}
