package main

import (
	"crypto/sha256"
	"encoding/pem"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestLocalTLSObservation(t *testing.T) {
	var requests atomic.Uint32
	server := httptest.NewTLSServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		requests.Add(1)
	}))
	defer server.Close()
	address := netip.MustParseAddrPort(strings.TrimPrefix(server.URL, "https://"))
	ca := filepath.Join(t.TempDir(), "ca.pem")
	if err := os.WriteFile(ca, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw}), 0600); err != nil {
		t.Fatal(err)
	}

	options := localTLSOptions{target: address.String(), name: address.Addr().String(), ca: ca}
	valid, err := options.endpoint()
	if err != nil || valid != address {
		t.Fatalf("endereço: %v, %v", valid, err)
	}
	report, err := observeLocalTLS(t.Context(), address, options)
	if err != nil || report.State != "observed" || report.Version == "" || report.Cipher == "" ||
		report.PeerSHA256 != fmt.Sprintf("%x", sha256.Sum256(server.Certificate().Raw)) ||
		report.PeerValidity == nil || report.PeerValidity.State != "within_period" {
		t.Fatalf("negociação: %+v, %v", report, err)
	}
	options.name = "wrong.synthetic.invalid"
	report, err = observeLocalTLS(t.Context(), address, options)
	if err == nil || report.State != "handshake_failed" || report.PeerValidity != nil || report.PeerSHA256 != "" {
		t.Fatalf("nome incorreto: %+v, %v", report, err)
	}
	report, err = observeLocalTLS(t.Context(), netip.MustParseAddrPort("192.0.2.245:5061"), options)
	if err == nil || report.State != "target_not_local" || requests.Load() != 0 {
		t.Fatalf("endereço externo ou payload: %+v, %v, %d", report, err, requests.Load())
	}
	options.target = "host.invalid:5061"
	if _, err := options.endpoint(); err == nil {
		t.Fatal("aceitou destino por nome")
	}
}

func TestLocalTLSHandshakeTimeout(t *testing.T) {
	listener, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	server := httptest.NewTLSServer(http.NotFoundHandler())
	defer server.Close()
	ca := filepath.Join(t.TempDir(), "ca.pem")
	if err := os.WriteFile(ca, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: server.Certificate().Raw}), 0600); err != nil {
		t.Fatal(err)
	}
	address := netip.MustParseAddrPort(listener.Addr().String())
	start := time.Now()
	report, err := observeLocalTLS(t.Context(), address, localTLSOptions{name: "localhost", ca: ca})
	if err == nil || report.State != "handshake_failed" || report.Version != "" || time.Since(start) > 3*time.Second {
		t.Fatalf("prazo de negociação: %+v, %v, %s", report, err, time.Since(start))
	}
}
