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
	"testing"
)

func TestMetricsEndpointLifecycle(t *testing.T) {
	admission := admissionPath(t)
	supervisor, err := startAdmissionSupervisor(admission, "sbc-a", exampleDir(t), Limits{Events: 1, Bytes: 8192})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
		defer cancel()
		if err := supervisor.shutdown(ctx); err != nil {
			t.Error(err)
		}
	})

	path := filepath.Join(filepath.Dir(admission), "metrics.sock")
	server, listener, err := supervisor.metricsEndpoint(path, false, EVIConfig{})
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	if info, err := os.Lstat(path); err != nil || info.Mode() != os.ModeSocket|0600 {
		t.Fatalf("expected private socket, got %v, %v", info, err)
	}
	if _, _, err := supervisor.metricsEndpoint(path, false, EVIConfig{}); err == nil {
		t.Fatal("duplicate bind succeeded")
	}
	publicDir := filepath.Join(filepath.Dir(admission), "public")
	if err := os.Mkdir(publicDir, 0755); err != nil {
		t.Fatal(err)
	}
	if _, _, err := supervisor.metricsEndpoint(filepath.Join(publicDir, "metrics.sock"), false, EVIConfig{}); err == nil {
		t.Fatal("bind with a public parent succeeded")
	}

	if _, _, err := supervisor.metricsEndpoint(publicDir+"/../other.sock", false, EVIConfig{}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("expected rejection of noncanonical path, got %v", err)
	}

	done := make(chan error, 1)
	go func() { done <- server.Serve(listener) }()
	defer server.Close()

	transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", path)
	}}
	defer transport.CloseIdleConnections()
	client := &http.Client{Transport: transport, Timeout: admissionIOTimeout}
	request := func(method, route string, status int) (http.Header, string) {
		t.Helper()
		req, err := http.NewRequest(method, "http://localhost"+route, nil)
		if err != nil {
			t.Fatal(err)
		}
		resp, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(resp.Body)
		if err != nil || resp.StatusCode != status {
			t.Fatalf("%s %s: got HTTP %d, error %v; want %d", method, route, resp.StatusCode, err, status)
		}
		return resp.Header, string(body)
	}
	ctx, cancel := context.WithTimeout(context.Background(), admissionIOTimeout)
	defer cancel()
	first := supervisor.current
	packet, _ := admissionPacket(t, admissionEvent(first))
	if err := tryAdmission(t, first, supervisor.spool, packet, false); err != nil {
		t.Fatal(err)
	}
	request(http.MethodPost, "/metrics", http.StatusMethodNotAllowed)
	request(http.MethodGet, "/unknown", http.StatusNotFound)
	request(http.MethodGet, journalFrameCapabilityRoute, http.StatusServiceUnavailable)
	headers, before := request(http.MethodGet, "/metrics", http.StatusOK)
	if headers.Get("Content-Type") != "text/plain; version=0.0.4; charset=utf-8" ||
		headers.Get("Cache-Control") != "no-store" ||
		!strings.Contains(before, "luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 1\n") {
		t.Fatal("unexpected response after admission")
	}
	if _, err := supervisor.replace(ctx); err != nil {
		t.Fatal(err)
	}
	if _, after := request(http.MethodGet, "/metrics", http.StatusOK); after != before {
		t.Fatal("replacement changed metrics")
	}
	if err := supervisor.shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if _, body := request(http.MethodGet, "/metrics", http.StatusServiceUnavailable); body != "CDR metrics unavailable\n" {
		t.Fatal("unexpected scrape response after spool shutdown")
	}
	if err := server.Shutdown(ctx); err != nil {
		t.Fatal(err)
	}
	if err := <-done; !errors.Is(err, http.ErrServerClosed) {
		t.Fatal(err)
	}
	if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("socket survived server shutdown: %v", err)
	}
}
