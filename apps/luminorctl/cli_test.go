package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestCLIArguments(t *testing.T) {
	for _, tt := range []struct {
		args string
		code int
		json bool
	}{
		{"--help", 0, false}, {"doctor --help", 0, false}, {"media --help", 0, false}, {"config --help", 0, false},
		{"banner --help", 0, false}, {"routing test --help", 0, false}, {"--json version", 0, true}, {"version", 0, false},
		{"network check --revision 0", 2, false}, {"health extra", 2, false}, {"doctor extra", 2, false}, {"config deployment --current 1", 2, false},
		{"config apply nope", 2, false}, {"routing test --revision 0", 2, false}, {"sip trunks", 2, false},
		{"logs --service unknown", 2, false}, {"--json sip sessions", 1, true}, {"--json restore", 1, true},
		{"--json upgrade", 1, true}, {"--json backup", 1, true}, {"--json banner --login", 0, false},
	} {
		t.Run(tt.args, func(t *testing.T) {
			var out, errOut bytes.Buffer
			got := run(strings.Fields(tt.args), &out, &errOut)
			if got != tt.code {
				t.Fatalf("exit %d, expected %d, stdout %q stderr %q", got, tt.code, out.String(), errOut.String())
			}
			if tt.json && !json.Valid(out.Bytes()) {
				t.Fatalf("invalid JSON: %q", out.String())
			}
			if strings.Contains(out.String(), "\x1b") {
				t.Fatal("nonterminal output contains ANSI")
			}
		})
	}
}

func TestManagementHTTPProbe(t *testing.T) {
	redirect := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		t.Error("a sonda seguiu um redirecionamento")
	}))
	defer redirect.Close()
	for _, tc := range []struct {
		name, body, want string
		status           int
	}{
		{"rejected", `{"error":"unauthorized"}`, "PASS", http.StatusUnauthorized},
		{"unknown-body", `{"error":"other"}`, "UNKNOWN", http.StatusUnauthorized},
		{"unexpected-success", `{"fixture":"private"}`, "WARN", http.StatusOK},
		{"redirect", "", "UNKNOWN", http.StatusFound},
		{"too-large", strings.Repeat("x", 513), "UNKNOWN", http.StatusUnauthorized},
		{"large-success", strings.Repeat("x", 513), "WARN", http.StatusOK},
		{"slow", "", "UNKNOWN", http.StatusUnauthorized},
	} {
		t.Run(tc.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if _, sent := r.Header["Authorization"]; r.Method != http.MethodGet || sent {
					t.Error("a sonda alterou a forma da consulta sem credencial")
				}
				if tc.name == "slow" {
					<-r.Context().Done()
					return
				}
				w.Header().Set("Location", redirect.URL)
				w.WriteHeader(tc.status)
				fmt.Fprint(w, tc.body)
			}))
			defer server.Close()
			ctx, cancel := context.WithTimeout(t.Context(), time.Second)
			defer cancel()
			result, evidence, _ := probeManagementHTTP(ctx, server.URL)
			if tc.name == "slow" && ctx.Err() != nil {
				t.Fatal("a sonda consumiu todo o prazo do chamador")
			}
			if result != tc.want {
				t.Fatalf("resultado %s, esperado %s (evidência %v)", result, tc.want, evidence)
			}
			if evidence != nil && evidence != tc.status {
				t.Fatalf("evidência deve conter somente o código HTTP: %v", evidence)
			}
		})
	}
}

func TestAdministrativeHTTP(t *testing.T) {
	stopped := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		t.Error("credentialed request followed a redirect")
	}))
	defer stopped.Close()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer local-fixture" {
			t.Error("authorization differs")
		}
		switch r.URL.Path {
		case "/accepted":
			w.WriteHeader(http.StatusAccepted)
			fmt.Fprint(w, `{"status":"pending"}`)
		case "/redirect":
			http.Redirect(w, r, stopped.URL, http.StatusFound)
		case "/limited":
			fmt.Fprint(w, `{"status":"pending"}`+strings.Repeat(" ", 96))
		case "/unavailable":
			w.WriteHeader(http.StatusServiceUnavailable)
		case "/forbidden":
			w.WriteHeader(http.StatusForbidden)
		case "/unauthorized":
			w.WriteHeader(http.StatusUnauthorized)
		case "/slow":
			<-r.Context().Done()
		}
	}))
	defer server.Close()
	for _, tt := range []struct {
		path   string
		status int
		fail   bool
	}{
		{"/accepted", 202, false}, {"/redirect", 302, true}, {"/limited", 200, true},
		{"/unavailable", 503, true}, {"/forbidden", 403, true}, {"/unauthorized", 401, true}, {"/slow", 0, true},
	} {
		t.Run(tt.path, func(t *testing.T) {
			ctx, stop := context.WithTimeout(t.Context(), 500*time.Millisecond)
			defer stop()
			var result struct {
				Status string `json:"status"`
			}
			status, err := apiRequest(ctx, server.URL+tt.path, "local-fixture", http.MethodGet, nil, &result, 32)
			if (err != nil) != tt.fail || status != tt.status {
				t.Fatalf("HTTP %d: %v", status, err)
			}
			if !tt.fail && result.Status != "pending" {
				t.Fatal("accepted request must stay pending")
			}
		})
	}
}

func TestProtectedToken(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("Linux permissions")
	}
	dir := t.TempDir()
	path := filepath.Join(dir, "token")
	if err := os.WriteFile(path, []byte("local-fixture\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if token, err := readAccessToken(path); token != "local-fixture" || err != nil {
		t.Fatalf("token read failed: %v", err)
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if _, err := readAccessToken(path); err == nil {
		t.Fatal("unprotected token accepted")
	}
	link := filepath.Join(dir, "link")
	if err := os.Symlink(path, link); err != nil {
		t.Fatal(err)
	}
	if _, err := readAccessToken(link); err == nil {
		t.Fatal("linked token accepted")
	}
}

func TestTrunkProjection(t *testing.T) {
	var trunk trunkConfig
	if err := json.Unmarshal([]byte(`{"id":"pbx","direction":"inbound","address":"192.0.2.10","port":5060,"max_caps":35,"digest":{"username":"example","secret_env":"SECRET_MARKER"},"caller_id":{"replacement":"55512345"},"availability":"up"}`), &trunk); err != nil {
		t.Fatal(err)
	}
	data, err := json.Marshal(trunk)
	if err != nil || trunk.ID != "pbx" || trunk.Transport != "udp" || trunk.Authentication != "Digest" || trunk.Availability != nil || trunk.MaxCPS == nil || *trunk.MaxCPS != 35 {
		t.Fatalf("trunk mismatch: %s %v", data, err)
	}
	for _, private := range []string{"SECRET_MARKER", "55512345", "username"} {
		if bytes.Contains(data, []byte(private)) {
			t.Fatalf("projection includes %s", private)
		}
	}
}

func TestBannerRendering(t *testing.T) {
	now := time.Now()
	snapshot := &system.HealthSnapshot{ObservedAt: now, Components: []system.HealthComponent{
		{Unit: system.SignalingUnit, Process: "running", Functional: system.HealthHealthy, ObservedAt: now},
		{Unit: system.MediaUnit, Process: "running", Functional: system.HealthUnavailable, ObservedAt: now, Assessment: system.HealthAssessment{State: "degraded"}},
	}}
	cfg, err := parseBanner([]byte("ENABLED=yes\nMODE=full\nOPERATIONS=yes\nNODE=sbc-01\nENVIRONMENT=lab"))
	if err != nil || !cfg.enabled {
		t.Fatalf("banner config: %v", err)
	}
	if _, err := parseBanner([]byte("NODE=bad\x1b[2J")); err == nil {
		t.Fatal("control character accepted")
	}
	var buf bytes.Buffer
	host := hostIdentity{Version: "0.1.0", Node: "local", OS: "Debian\x1b[2J", Arch: "amd64"}
	if err := renderBanner(&buf, cfg, host, snapshot, false, false); err != nil {
		t.Fatal(err)
	}
	text := buf.String()
	for _, value := range []string{"sbc-01", "Degraded", "Unknown", "Running"} {
		if !strings.Contains(text, value) {
			t.Errorf("missing %s", value)
		}
	}
	for _, line := range strings.Split(text, "\n") {
		if len(line) > 80 || !utf8.ValidString(line) || strings.Contains(line, "\x1b") || strings.Contains(line, "█") {
			t.Errorf("invalid ASCII line %q", line)
		}
	}
	buf.Reset()
	cfg.mode = "logo"
	if err := renderBanner(&buf, cfg, host, snapshot, true, true); err != nil {
		t.Fatal(err)
	}
	if text := buf.String(); !strings.Contains(text, "\x1b[94m") || !strings.Contains(text, "█") || strings.Contains(text, "sbc-01") {
		t.Fatalf("unexpected logo: %q", text)
	}
	snapshot.Stale = true
	if overallBanner(snapshot) != "Unknown" || overallBanner(nil) != "Unknown" {
		t.Fatal("stale or missing health treated as observed")
	}
}

func TestUnixAgentTimeout(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("local Unix socket fixture")
	}
	socket := filepath.Join(t.TempDir(), "agent.sock")
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	defer listener.Close()
	server := http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/health/history" || r.Header.Get("Authorization") != "" {
			t.Error("unexpected request to agent")
		}
		<-r.Context().Done()
	})}
	defer server.Close()
	go server.Serve(listener)
	ctx, cancel := context.WithTimeout(t.Context(), bannerTimeout)
	defer cancel()
	var result system.HealthSnapshot
	if err := agentRead(ctx, socket, "/v1/health/history", &result); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("timeout: %v", err)
	}
}

func TestBoundedProcess(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("Linux fixture")
	}
	ctx, stop := context.WithTimeout(t.Context(), time.Second)
	defer stop()
	data, err := localCommand(ctx, 3, "/usr/bin/printf", "oversized")
	if err == nil || len(data) > 3 {
		t.Fatalf("overflow: %q %v", data, err)
	}
}

func TestConfigurationResponseShape(t *testing.T) {
	empty := configuration.Validation{}
	for _, payload := range []string{"null", "{}", "{\"id\":11,\"revision_id\":8,\"status\":\"pending\"}"} {
		var deployment configuration.Deployment
		if err := json.Unmarshal([]byte(payload), &deployment); err != nil {
			t.Fatal(err)
		}
		if validConfigurationResult("apply", 7, http.StatusAccepted, false, deployment, empty) {
			t.Errorf("unconfirmed request: %s", payload)
		}
	}
	deployment := configuration.Deployment{ID: 11, RevisionID: 7, Status: "pending"}
	if !validConfigurationResult("apply", 7, http.StatusAccepted, false, deployment, empty) ||
		validConfigurationResult("apply", 7, http.StatusOK, false, deployment, empty) {
		t.Fatal("HTTP 202 required for queued operations")
	}
	deployment.Status = "failed"
	if !validConfigurationResult("deployment", 11, http.StatusOK, false, deployment, empty) {
		t.Fatal("legacy deployment lookup must report failed operations")
	}
}
