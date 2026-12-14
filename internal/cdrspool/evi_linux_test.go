//go:build linux

package cdrspool

import (
	"context"
	"errors"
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
	done := make(chan error, 1)
	go func() { done <- receiver.serve("sbc-a", spool) }()
	defer func() {
		if err := receiver.close(); err != nil {
			t.Error(err)
		}
		if err := <-done; !errors.Is(err, net.ErrClosed) {
			t.Error(err)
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
		cmd := exec.CommandContext(t.Context(), executable, "-test.run", "^TestEVISenderHelper$")
		cmd.Env = append(os.Environ(), "LUMINOR_TEST_EVI_PATH="+path, "LUMINOR_TEST_EVI_PAYLOAD="+raw)
		if os.Geteuid() == 0 {
			cmd.SysProcAttr = &syscall.SysProcAttr{Credential: &syscall.Credential{Uid: publisher, Gid: gid}}
		}
		if log, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("send as %d: %v: %s", publisher, err, log)
		}
	}
	if os.Geteuid() == 0 {
		// Another UID has the writer group and can submit the packet. The
		// receiver must still ignore it based on kernel credentials.
		send(uid-1, eviFixture(2))
	}
	send(uid, eviFixture(3)+strings.Repeat(" ", maxEVIDatagram))
	send(uid, eviFixture(1))
	deadline := time.Now().Add(5 * time.Second)
	for {
		usage, err := spool.Usage()
		if err != nil {
			t.Fatal(err)
		}
		if usage.PendingEvents != 0 {
			if usage.PendingEvents != 1 {
				t.Fatalf("unexpected datagrams queued: %+v", usage)
			}
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("valid event was not admitted")
		}
		time.Sleep(10 * time.Millisecond)
	}
	var records []Event
	if err := spool.Replay(context.Background(), func(_ context.Context, event Event) error {
		records = append(records, event)
		return nil
	}); err != nil || len(records) != 1 || records[0].Kind != cdrStarted {
		t.Fatalf("unexpected replay: %+v, %v", records, err)
	}
}
