//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

func eviFixture(sequence uint64) string {
	kind := [...]string{"", cdrStarted, cdrAnswered, cdrEnded}
	status := [...]string{"", "0", "200", "200"}
	return `{"jsonrpc":"2.0","method":"E_LUMINOR_P7_CDR","params":{"node":"sbc-a","generation":"` +
		strings.Repeat("ab", 16) + `","call":"` + strings.Repeat("c", 64) + `","origin":"` +
		strings.Repeat("d", 64) + `","worker":42,"receive_socket":"udp:127.0.0.20:5060","kind":"` +
		kind[sequence] + `","sequence":` + strconv.FormatUint(sequence, 10) +
		`,"seconds":1796550000,"microseconds":100,"status":` + status[sequence] + `}}`
}

func TestParseEVINotification(t *testing.T) {
	for sequence := uint64(1); sequence <= 3; sequence++ {
		record, err := parseEVINotification([]byte(eviFixture(sequence)), "sbc-a")
		if err != nil || record.Identity.Sequence != sequence || record.Identity.Boot != strings.Repeat("ab", 16) {
			t.Fatalf("record %d: %+v, %v", sequence, record, err)
		}
		payload := string(record.CDR)
		if !strings.Contains(payload, "observed_at") || strings.Contains(payload, "127.0.0.20") ||
			strings.Contains(payload, "origin") || strings.Contains(payload, "worker") {
			t.Fatalf("unexpected projected payload: %s", payload)
		}
	}
	raw := eviFixture(1)
	for name, sample := range map[string]string{
		"wrong publisher node":   strings.Replace(raw, "sbc-a", "other", 1),
		"duplicate parameter":    strings.Replace(raw, `"seconds":`, `"status":0,"seconds":`, 1),
		"duplicate envelope":     strings.Replace(raw, `"params":`, `"method":"unknown","params":`, 1),
		"unknown field":          strings.Replace(raw, `"seconds":`, `"identity":"raw","seconds":`, 1),
		"missing field":          strings.Replace(raw, `,"status":0`, "", 1),
		"null field":             strings.Replace(raw, `"status":0`, `"status":null`, 1),
		"wrong sequence":         strings.Replace(raw, `"sequence":1`, `"sequence":2`, 1),
		"wrong status":           strings.Replace(raw, `"status":0`, `"status":200`, 1),
		"timestamp out of range": strings.Replace(raw, "1796550000", "253402300800", 1),
		"trailing JSON":          raw + `{}`,
		"oversized":              raw + strings.Repeat(" ", maxEVIDatagram),
		"invalid UTF-8":          raw + "\xff",
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := parseEVINotification([]byte(sample), "sbc-a"); !errors.Is(err, ErrInvalid) {
				t.Fatalf("want ErrInvalid, got %v", err)
			}
		})
	}
}

func eviOutcomeFixture(kind string, sequence uint64, seconds int, status int16, scope string) string {
	prefix, _, _ := strings.Cut(eviFixture(1), `"kind":`)
	return prefix + fmt.Sprintf(`"kind":%q,"sequence":%d,"seconds":%d,"microseconds":100,"status":%d%s}}`,
		kind, sequence, seconds, status, scope)
}

func TestParseEVIOutcome(t *testing.T) {
	const egress = `,"leg":"egress","attempt":1`
	for _, valid := range []struct {
		kind     string
		sequence uint64
		status   int16
		scope    string
		leg      string
		attempt  uint32
	}{
		{cdrAnswered, 2, 202, "", "", 0},
		{cdrEnded, 3, 486, "", "", 0},
		{cdrEnded, 3, 487, `,"leg":"","attempt":0`, "", 0},
		{cdrStarted, 4, 0, egress, eviEgressLeg, 1},
		{cdrEnded, 5, 503, egress, eviEgressLeg, 1},
		{cdrEnded, 8589934593, 699, `,"leg":"egress","attempt":4294967295`, eviEgressLeg, ^uint32(0)},
	} {
		call, err := parseEVINotification([]byte(eviOutcomeFixture(valid.kind, valid.sequence, 1796550000, valid.status, valid.scope)), "sbc-a")
		if err != nil || call.Leg != valid.leg || call.Attempt != valid.attempt || call.Identity.Sequence != valid.sequence {
			t.Fatalf("unexpected parsed outcome for %s sequence %d: %+v, %v", valid.kind, valid.sequence, call, err)
		}
		fact, err := decodeMilestone(call)
		if err != nil || fact == nil || (valid.status == 0 && fact.SIPResponse != nil) ||
			(valid.status != 0 && (fact.SIPResponse == nil || *fact.SIPResponse != valid.status)) {
			t.Fatalf("unexpected projected status for sequence %d: %+v, %v", valid.sequence, fact, err)
		}
	}
	for _, invalid := range []struct {
		name     string
		kind     string
		sequence uint64
		status   int16
		scope    string
	}{
		{"provisional terminal response", cdrEnded, 3, 180, ""},
		{"missing final response", cdrEnded, 3, 0, ""},
		{"unsupported response", cdrEnded, 5, 700, egress},
		{"session sequence reused", cdrEnded, 3, 503, egress},
		{"attempt sequence reused", cdrEnded, 4, 503, egress},
		{"no leg", cdrEnded, 5, 503, `,"attempt":1`},
		{"no attempt", cdrEnded, 5, 503, `,"leg":"egress"`},
		{"zero egress attempt", cdrEnded, 3, 486, `,"leg":"egress","attempt":0`},
		{"foreign leg", cdrEnded, 5, 503, `,"leg":"other","attempt":1`},
		{"attempt overflow", cdrEnded, 5, 503, `,"leg":"egress","attempt":4294967296`},
		{"attempt answered phase", cdrAnswered, 5, 200, egress},
		{"start with final status", cdrStarted, 4, 503, egress},
	} {
		t.Run(invalid.name, func(t *testing.T) {
			raw := eviOutcomeFixture(invalid.kind, invalid.sequence, 1796550000, invalid.status, invalid.scope)
			if _, err := parseEVINotification([]byte(raw), "sbc-a"); !errors.Is(err, ErrInvalid) {
				t.Fatalf("want ErrInvalid, got %v", err)
			}
		})
	}
}

func TestEVISenderHelper(t *testing.T) {
	path := os.Getenv("LUMINOR_TEST_EVI_PATH")
	if path == "" {
		t.Skip("subprocess helper")
	}
	conn, err := net.DialUnix("unixgram", nil, &net.UnixAddr{Name: path, Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if _, err := conn.Write([]byte(os.Getenv("LUMINOR_TEST_EVI_PAYLOAD"))); err != nil {
		t.Fatal(err)
	}
}

func TestEVISocketVerifiesPublisherUID(t *testing.T) {
	t.Run("single", func(t *testing.T) { testEVISocketVerifiesPublisherUID(t, false) })
	t.Run("batch", func(t *testing.T) { testEVISocketVerifiesPublisherUID(t, true) })
}

func testEVISocketVerifiesPublisherUID(t *testing.T, batch bool) {
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	if uid == 0 {
		uid, gid = 65531, 65531
	} else if gid == 0 {
		t.Skip("test requires a non-root writer group")
	}
	directory, err := os.MkdirTemp("", "cdr-evi-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(directory)
	path := filepath.Join(directory, "events.sock")
	receiver, err := listenEVI(t.Context(), path, uid, gid)
	if err != nil {
		t.Fatal(err)
	}
	spool, err := Open(exampleDir(t), Limits{Events: 4, Bytes: 8192})
	if err != nil {
		receiver.close()
		t.Fatal(err)
	}
	defer spool.Close()
	var done chan error
	defer func() {
		if err := receiver.close(); err != nil {
			t.Error(err)
		}
		if done != nil {
			if err := <-done; !errors.Is(err, net.ErrClosed) {
				t.Error(err)
			}
		}
	}()
	for target, mode := range map[string]os.FileMode{directory: 0750, path: 0660} {
		info, err := os.Stat(target)
		if err != nil || info.Mode().Perm() != mode || info.Sys().(*syscall.Stat_t).Gid != gid {
			t.Fatalf("unexpected socket directory permissions for %s: %v, %v", target, info, err)
		}
	}
	executable := os.Args[0]
	if os.Geteuid() == 0 {
		// The Go build directory is private to root. Give the helper a
		// path traversable by the configured test writer group.
		binary, err := os.ReadFile(executable)
		if err != nil {
			t.Fatal(err)
		}
		executable = filepath.Join(directory, "writer")
		if err := os.WriteFile(executable, binary, 0755); err != nil {
			t.Fatal(err)
		}
	}
	send := func(publisher uint32, raw string) {
		t.Helper()
		ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
		defer cancel()
		cmd := exec.CommandContext(ctx, executable, "-test.run", "^TestEVISenderHelper$")
		cmd.Env = append(os.Environ(), "LUMINOR_TEST_EVI_PATH="+path, "LUMINOR_TEST_EVI_PAYLOAD="+raw)
		if os.Geteuid() == 0 {
			cmd.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: publisher, Gid: gid}}
		}
		if log, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("send as %d: %v: %s", publisher, err, log)
		}
	}
	// Populate both the blocking receive and opportunistic drain before
	// starting the service. Each invalid datagram has a distinct identity.
	send(uid, eviFixture(1))
	if os.Geteuid() == 0 {
		// Another UID has the writer group and can submit the packet. The
		// receiver must still ignore it based on kernel credentials.
		send(uid-1, eviFixture(2))
	}
	send(uid, eviFixture(3)+strings.Repeat(" ", maxEVIDatagram))
	send(uid, eviOutcomeFixture(cdrStarted, 4, 1796550000, 0, `,"leg":"egress","attempt":1`))
	done = make(chan error, 1)
	go func() { done <- receiver.serve("sbc-a", spool, batch) }()
	deadline := time.Now().Add(5 * time.Second)
	for {
		usage, err := spool.Usage()
		if err != nil {
			t.Fatal(err)
		}
		if usage.PendingEvents >= 2 {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("valid event was not admitted")
		}
		time.Sleep(10 * time.Millisecond)
	}
	records := make(map[uint64]bool)
	if err := spool.Replay(context.Background(), func(_ context.Context, event Event) error {
		records[event.Identity.Sequence] = true
		return nil
	}); err != nil || len(records) != 2 || !records[1] || !records[4] {
		t.Fatalf("unexpected replay: %+v, %v", records, err)
	}
}

func TestAvailableEVIClosesPassedDescriptor(t *testing.T) {
	directory := t.TempDir()
	path := filepath.Join(directory, "rights.sock")
	addr := &net.UnixAddr{Name: path, Net: "unixgram"}
	receiver, err := net.ListenUnixgram("unixgram", addr)
	if err != nil {
		t.Fatal(err)
	}
	defer receiver.Close()
	raw, err := receiver.SyscallConn()
	if err != nil {
		t.Fatal(err)
	}
	var payload [16]byte
	ancillary := make([]byte, syscall.CmsgSpace(4))
	if _, _, _, err := readAvailableEVI(raw, payload[:], ancillary); !errors.Is(err, syscall.EAGAIN) {
		t.Fatalf("initial opportunistic read: %v", err)
	}
	sender, err := net.ListenUnixgram("unixgram", &net.UnixAddr{Name: filepath.Join(directory, "sender.sock"), Net: "unixgram"})
	if err != nil {
		t.Fatal(err)
	}
	defer sender.Close()
	file, err := os.Open("/dev/null")
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	for _, count := range []int{1, 4} {
		outgoing := make([]int, count)
		for i := range outgoing {
			outgoing[i] = int(file.Fd())
		}
		if _, _, err := sender.WriteMsgUnix([]byte("fixture"), syscall.UnixRights(outgoing...), addr); err != nil {
			t.Fatal(err)
		}
		n, oob, flags, err := readAvailableEVI(raw, payload[:], ancillary)
		if err != nil || string(payload[:n]) != "fixture" || (flags&syscall.MSG_CTRUNC != 0) != (count > 1) {
			t.Fatalf("reading passed descriptor: n=%d, flags=%d, err=%v", n, flags, err)
		}
		messages, err := syscall.ParseSocketControlMessage(ancillary[:oob])
		if err != nil || len(messages) != 1 {
			t.Fatalf("want one control message, got %v, %v", messages, err)
		}
		fds, err := syscall.ParseUnixRights(&messages[0])
		if err != nil || len(fds) == 0 || (len(fds) < count) != (count > 1) {
			t.Fatalf("unexpected delivered descriptors: %v, %v", fds, err)
		}
		for _, fd := range fds {
			fdFlags, _, errno := syscall.Syscall(syscall.SYS_FCNTL, uintptr(fd), syscall.F_GETFD, 0)
			if errno != 0 || fdFlags&syscall.FD_CLOEXEC == 0 {
				t.Errorf("descriptor %d has flags=%d, errno=%v", fd, fdFlags, errno)
			}
		}
		if eviSender(ancillary[:oob], uint32(os.Geteuid())) {
			t.Fatal("trusted a datagram carrying descriptors")
		}
		for _, fd := range fds {
			_, _, errno := syscall.Syscall(syscall.SYS_FCNTL, uintptr(fd), syscall.F_GETFD, 0)
			if errno != syscall.EBADF {
				t.Errorf("descriptor %d was not closed: errno=%v", fd, errno)
			}
		}
	}
}

func TestEVIWaveKeepsSuffixAfterConflict(t *testing.T) {
	spool := openExample(t, exampleDir(t), Limits{Events: 4, Bytes: 8192})
	first, second := eventExample(1), eventExample(2)
	conflict := first
	conflict.Kind = "different"
	if failed := persistEVIWave(spool, []Event{first, conflict, second}, 0); failed != 1 {
		t.Fatalf("want only the conflicting record rejected, got %d failures", failed)
	}
	usage, err := spool.Usage()
	if err != nil || usage.PendingEvents != 2 {
		t.Fatalf("valid suffix was dropped: %+v, %v", usage, err)
	}
}

func TestEVIBatchBoundsReadsAndFlushesOnClose(t *testing.T) {
	spool := openExample(t, exampleDir(t), Limits{Events: 12, Bytes: 8192})
	const uid = 42
	const total = eviBatchLimit + 2
	credentials := syscall.UnixCredentials(&syscall.Ucred{Pid: 1, Uid: uid, Gid: uid})
	received, waves := 0, 0
	err := serveEVIDatagrams("sbc-a", spool, uid, eviBatchLimit, func(payload, ancillary []byte, wait bool) (int, int, int, error) {
		if wait {
			usage, err := spool.Usage()
			if err != nil || usage.PendingEvents != received || received != waves*eviBatchLimit {
				t.Fatalf("blocking read arrived before flushing its bounded predecessor: %+v, err = %v", usage, err)
			}
			waves++
		}
		if received == total {
			return 0, 0, 0, net.ErrClosed
		}
		received++
		record := strings.Replace(eviFixture(1), strings.Repeat("c", 64), fmt.Sprintf("%064x", received), 1)
		return copy(payload, record), copy(ancillary, credentials), 0, nil
	})
	usage, usageErr := spool.Usage()
	if !errors.Is(err, net.ErrClosed) || usageErr != nil || usage.PendingEvents != total || waves != 2 {
		t.Fatalf("close did not persist the final partial wave: usage = %+v, waves = %d, err = %v, usageErr = %v",
			usage, waves, err, usageErr)
	}
}

func TestEVIBatchRequiresRecoveryJournal(t *testing.T) {
	config := ServiceConfig{StateDir: t.TempDir(), EVI: EVIConfig{Socket: "/unused.sock", Batch: true}}
	for _, path := range []string{"", "relative.journal", filepath.Join(config.StateDir, "journal")} {
		config.EVI.Journal = path
		if err := Run(t.Context(), config, func(context.Context, Event) error { return nil }); !errors.Is(err, ErrInvalid) {
			t.Fatalf("want ErrInvalid without a suitable journal directory (%q), got %v", path, err)
		}
	}
}
