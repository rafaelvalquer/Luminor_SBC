//go:build linux

package cdrspool

import (
	"context"
	"encoding/json"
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

func TestServiceAdmissionAndReplay(t *testing.T) {
	root, err := os.MkdirTemp("", "cdr-service-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(root)
	private := filepath.Join(root, "admission")
	shared := filepath.Join(root, "metrics")
	state := filepath.Join(root, "spool")
	for path, mode := range map[string]os.FileMode{private: 0700, shared: 0700, state: 0700} {
		if err := os.Mkdir(path, mode); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(path, mode); err != nil {
			t.Fatal(err)
		}
	}
	config := ServiceConfig{
		Node: "test-node", StateDir: state,
		AdmissionSocket: filepath.Join(private, "admission.sock"),
		MetricsSocket:   filepath.Join(shared, "metrics.sock"),
		Limits:          Limits{Events: 2, Bytes: 8192},
	}
	ctx, cancel := context.WithCancel(t.Context())
	done := make(chan error, 1)
	var sinkReady atomic.Bool
	delivered := make(chan Event, 1)
	go func() {
		done <- Run(ctx, config, func(ctx context.Context, event Event) error {
			if !sinkReady.Load() {
				return errors.New("sink offline")
			}
			select {
			case delivered <- event:
				return nil
			case <-ctx.Done():
				return ctx.Err()
			}
		})
	}()
	defer func() {
		cancel()
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(15 * time.Second):
			t.Error("service did not stop")
		}
	}()

	wait := func(check func() bool) {
		t.Helper()
		deadline := time.Now().Add(7 * time.Second)
		for time.Now().Before(deadline) {
			if check() {
				return
			}
			time.Sleep(15 * time.Millisecond)
		}
		t.Fatal("service did not reach expected state")
	}
	var descriptor admissionDescriptor
	wait(func() bool {
		b, err := os.ReadFile(filepath.Join(private, "admission.json"))
		return err == nil && json.Unmarshal(b, &descriptor) == nil
	})
	if descriptor.Node != config.Node || descriptor.Generation == "" || descriptor.Socket != config.AdmissionSocket {
		t.Fatalf("unexpected admission descriptor %+v", descriptor)
	}
	for path, mode := range map[string]os.FileMode{
		config.AdmissionSocket:                   os.ModeSocket | 0600,
		config.MetricsSocket:                     os.ModeSocket | 0660,
		filepath.Join(private, "admission.json"): 0600,
		shared:                                   os.ModeDir | 0750,
	} {
		if info, err := os.Lstat(path); err != nil || info.Mode() != mode {
			t.Fatalf("unexpected mode for %s: %v, %v", path, info, err)
		}
	}
	conn, err := net.DialUnix("unixpacket", nil, &net.UnixAddr{Net: "unixpacket", Name: descriptor.Socket})
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if err := conn.SetDeadline(time.Now().Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	event := eventExample(1)
	event.Identity.Node, event.Identity.Boot = descriptor.Node, descriptor.Generation
	packet, _ := admissionPacket(t, event)
	if _, err := conn.Write(packet); err != nil {
		t.Fatal(err)
	}
	ack := make([]byte, 128)
	n, err := conn.Read(ack)
	if err != nil || string(ack[:n]) != admissionAck {
		t.Fatalf("expected durable ACK, got %q: %v", ack[:n], err)
	}

	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", config.MetricsSocket)
	}}
	defer transport.CloseIdleConnections()
	client := &http.Client{Transport: transport, Timeout: time.Second}
	observe := func(count string) bool {
		resp, err := client.Get("http://localhost/metrics")
		if err != nil {
			return false
		}
		defer resp.Body.Close()
		payload, err := io.ReadAll(resp.Body)
		sample := string(payload)
		return err == nil && resp.StatusCode == http.StatusOK &&
			strings.Contains(sample, "luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 1\n") &&
			strings.Contains(sample, "luminor_sbc_cdr_spool_pending_events "+count+"\n")
	}
	wait(func() bool { return observe("1") })
	sinkReady.Store(true)
	select {
	case accepted := <-delivered:
		if accepted.Identity != event.Identity {
			t.Fatalf("unexpected replay identity %+v", accepted.Identity)
		}
	case <-time.After(7 * time.Second):
		t.Fatal("record remained queued after sink recovered")
	}
	wait(func() bool { return observe("0") })
}
