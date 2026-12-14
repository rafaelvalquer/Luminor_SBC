//go:build linux

package main

import (
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

const testCDRMetrics = "# TYPE luminor_sbc_cdr_admission_total counter\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"rejected\"} 0\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"receive_error\"} 0\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"queue_full\"} 1\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"persist_error\"} 0\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 3\n" +
	"luminor_sbc_cdr_admission_total{outcome=\"ack_error\"} 0\n" +
	"luminor_sbc_cdr_spool_pending_events 1\n" +
	"luminor_sbc_cdr_spool_pending_bytes 847\n" +
	"luminor_sbc_cdr_spool_limit_events 1\n" +
	"luminor_sbc_cdr_spool_limit_bytes 8192\n"

const testCDRJournalMetrics = "luminor_sbc_cdr_journal_pending_bytes 64\n" +
	"luminor_sbc_cdr_journal_retained_bytes 128\n" +
	"luminor_sbc_cdr_journal_replay_up 1\n" +
	"luminor_sbc_cdr_journal_last_checkpoint_timestamp_seconds 1728000000\n"

const testCDRJournalFilesystemMetrics = "luminor_sbc_cdr_journal_filesystem_stats_up 1\n" +
	"luminor_sbc_cdr_journal_filesystem_available_bytes 4096\n" +
	"luminor_sbc_cdr_journal_filesystem_available_inodes 7\n" +
	"luminor_sbc_cdr_journal_filesystem_total_inodes 20\n"

func TestCDRMetricsSocketAuthorizationAndSnapshot(t *testing.T) {
	dir := t.TempDir()
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "metrics.sock")
	listener, err := net.Listen("unix", path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = listener.Close() })
	if err := os.Chmod(path, 0600); err != nil {
		t.Fatal(err)
	}
	var calls atomic.Int32
	var badRequest, largeHeader atomic.Bool
	var payload atomic.Value
	payload.Store(testCDRMetrics + "# sensitive metadata stays private\n")
	var status atomic.Int32
	status.Store(http.StatusOK)
	server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls.Add(1)
		if r.Method != http.MethodGet || r.URL.Path != "/metrics" || r.Header.Get("Authorization") != "" {
			badRequest.Store(true)
		}
		w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
		if status.Load() == http.StatusFound {
			w.Header().Set("Location", "http://localhost/other")
		}
		if largeHeader.Load() {
			w.Header().Set("X-Test-Large", strings.Repeat("x", 16<<10))
		}
		w.WriteHeader(int(status.Load()))
		_, _ = io.WriteString(w, payload.Load().(string))
	})}
	t.Cleanup(func() { _ = server.Close() })
	go func() { _ = server.Serve(listener) }()

	token := cdrMetricsTokenPrefix + strings.Repeat("01", 32)
	tokenFile := "cdr_metrics_token"
	if err := os.WriteFile(filepath.Join(dir, tokenFile), []byte(token), 0600); err != nil {
		t.Fatal(err)
	}
	credential, err := loadMetricsCredential(dir, tokenFile, cdrMetricsTokenPrefix)
	if err != nil {
		t.Fatal(err)
	}
	scraper, err := newCDRMetricsScraper(path, credential)
	if err != nil {
		t.Fatal(err)
	}

	const route = "/api/v1/cdr/metrics"
	handler := routes(nil, auth.Store{}, t.Context(), scrapeCredentials{cdr: scraper})
	get := func(path, secret string) *httptest.ResponseRecorder {
		t.Helper()
		request := httptest.NewRequest(http.MethodGet, path, nil)
		if secret != "" {
			request.Header.Set("Authorization", "Bearer "+secret)
		}
		recorder := httptest.NewRecorder()
		handler.ServeHTTP(recorder, request)
		return recorder
	}
	for _, wrong := range []string{"", token[:len(token)-1] + "f", collectionMetricsTokenPrefix + strings.Repeat("01", 32)} {
		if res := get(route, wrong); res.Code != http.StatusUnauthorized {
			t.Fatalf("unexpected response to invalid credentials: %d", res.Code)
		}
	}
	for _, forbidden := range []string{"/api/v1/sip/metrics", "/api/v1/media/metrics", "/api/v1/system/metrics", "/api/v1/system/collection/metrics"} {
		if res := get(forbidden, token); res.Code != http.StatusUnauthorized {
			t.Fatalf("CDR credential accepted at %s: %d", forbidden, res.Code)
		}
	}
	if calls.Load() != 0 {
		t.Fatal("unauthorized scrape reached the Unix socket")
	}

	response := get(route, token)
	if response.Code != http.StatusOK ||
		response.Header().Get("Content-Type") != "text/plain; version=0.0.4; charset=utf-8" ||
		response.Header().Get("Cache-Control") != "no-store" ||
		response.Header().Get("X-Content-Type-Options") != "nosniff" {
		t.Fatalf("unexpected response: %d %v", response.Code, response.Header())
	}
	for _, sample := range strings.Split(strings.TrimSpace(testCDRMetrics), "\n") {
		if !strings.Contains(response.Body.String(), sample+"\n") {
			t.Fatalf("missing sample %q", sample)
		}
	}
	if strings.Contains(response.Body.String(), "sensitive metadata") || badRequest.Load() {
		t.Fatal("private metadata crossed the bridge")
	}
	if strings.Contains(response.Body.String(), cdrJournalMetricPrefix) {
		t.Fatal("legacy spool snapshot was expanded with synthetic journal metrics")
	}
	journalDown := strings.NewReplacer("pending_bytes 64", "pending_bytes 0",
		"retained_bytes 128", "retained_bytes 0", "replay_up 1", "replay_up 0").Replace(testCDRJournalMetrics)
	filesystemWithoutInodes := strings.NewReplacer("available_inodes 7", "available_inodes 0",
		"total_inodes 20", "total_inodes 0").Replace(testCDRJournalFilesystemMetrics)
	filesystemFull := strings.NewReplacer("available_bytes 4096", "available_bytes 0",
		"available_inodes 7", "available_inodes 0").Replace(testCDRJournalFilesystemMetrics)
	filesystemDown := strings.NewReplacer("stats_up 1", "stats_up 0",
		"available_bytes 4096", "available_bytes 0").Replace(filesystemWithoutInodes)
	for _, snapshot := range []string{
		testCDRJournalMetrics,
		journalDown,
		testCDRJournalMetrics + testCDRJournalFilesystemMetrics,
		journalDown + testCDRJournalFilesystemMetrics,
		testCDRJournalMetrics + filesystemWithoutInodes,
		testCDRJournalMetrics + filesystemFull,
		testCDRJournalMetrics + filesystemDown,
	} {
		payload.Store(testCDRMetrics + snapshot)
		response := get(route, token)
		if response.Code != http.StatusOK {
			t.Fatalf("valid journal snapshot returned HTTP %d", response.Code)
		}
		storageMetric := cdrJournalMetricPrefix + "filesystem_stats_up"
		if strings.Contains(response.Body.String(), storageMetric) != strings.Contains(snapshot, storageMetric) {
			t.Fatal("unexpected filesystem metrics presence")
		}
		for _, sample := range strings.Split(strings.TrimSpace(snapshot), "\n") {
			name, _, _ := strings.Cut(sample, " ")
			if !strings.Contains(response.Body.String(), "# TYPE "+name+" gauge\n"+sample+"\n") {
				t.Fatalf("missing journal gauge %q", sample)
			}
		}
	}

	assertUnavailable := func(detail string) {
		t.Helper()
		result := get(route, token)
		if result.Code != http.StatusServiceUnavailable ||
			result.Header().Get("Cache-Control") != "no-store" ||
			strings.Contains(result.Body.String(), cdrAdmissionMetric) {
			t.Fatalf("%s: origin response reached the client: %d %q", detail, result.Code, result.Body.String())
		}
	}
	for _, bad := range []string{
		testCDRMetrics + "not_allowlisted 1\n",
		testCDRMetrics + "luminor_sbc_cdr_spool_limit_events 1\n",
		strings.Replace(testCDRMetrics, "ack_sent", "something_else", 1),
		strings.Replace(testCDRMetrics, "pending_events 1", "pending_events -1", 1),
		strings.Replace(testCDRMetrics, "pending_events 1", "pending_events 2", 1),
		strings.Replace(testCDRMetrics, "limit_bytes 8192", "limit_bytes 9223372036854775808", 1),
		testCDRMetrics + "#" + strings.Repeat("a", cdrMetricsMaxBytes),
		testCDRMetrics + "luminor_sbc_cdr_journal_replay_up 1\n",
		testCDRMetrics + strings.Replace(testCDRJournalMetrics, "replay_up 1", "replay_up 2", 1),
		testCDRMetrics + strings.Replace(testCDRJournalMetrics, "retained_bytes 128", "retained_bytes 63", 1),
		testCDRMetrics + strings.Replace(testCDRJournalMetrics, "pending_bytes 64", "pending_bytes{source=\"sealed\"} 64", 1),
		testCDRMetrics + testCDRJournalMetrics + "luminor_sbc_cdr_journal_replay_up 0\n",
		testCDRMetrics + testCDRJournalFilesystemMetrics,
		testCDRMetrics + testCDRJournalMetrics + "luminor_sbc_cdr_journal_filesystem_stats_up 1\n",
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(testCDRJournalFilesystemMetrics, "stats_up 1", "stats_up 2", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(testCDRJournalFilesystemMetrics, "available_inodes 7", "available_inodes 21", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(testCDRJournalFilesystemMetrics, "total_inodes 20", "total_inodes 0", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(testCDRJournalFilesystemMetrics, "available_bytes 4096", "available_bytes{path=\"journal\"} 4096", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(filesystemDown, "available_bytes 0", "available_bytes 1", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.Replace(filesystemDown, "total_inodes 0", "total_inodes 1", 1),
		testCDRMetrics + testCDRJournalMetrics + strings.NewReplacer("available_inodes 0", "available_inodes 1", "total_inodes 0", "total_inodes 2").Replace(filesystemDown),
	} {
		payload.Store(bad)
		assertUnavailable("invalid snapshot")
	}
	payload.Store(testCDRMetrics)
	status.Store(http.StatusFound)
	previousCalls := calls.Load()
	assertUnavailable("redirect")
	if calls.Load() != previousCalls+1 {
		t.Fatal("the CDR client followed a redirect")
	}
	status.Store(http.StatusOK)
	largeHeader.Store(true)
	assertUnavailable("oversized headers")
	largeHeader.Store(false)
	if err := os.Chmod(path, 0660); err != nil {
		t.Fatal(err)
	}
	assertUnavailable("group socket with private directory")
	if err := os.Chmod(dir, 0750); err != nil {
		t.Fatal(err)
	}
	if response := get(route, token); response.Code != http.StatusOK {
		t.Fatalf("group socket: unexpected HTTP %d", response.Code)
	}
	if err := os.Chmod(dir, 0770); err != nil {
		t.Fatal(err)
	}
	assertUnavailable("group-writable directory")
	if err := os.Chmod(dir, 0755); err != nil {
		t.Fatal(err)
	}
	assertUnavailable("public directory")
	if err := listener.Close(); err != nil {
		t.Fatal(err)
	}
	assertUnavailable("closed socket")
	if _, err := newCDRMetricsScraper(fmt.Sprintf("%s/../metrics.sock", dir), credential); err == nil {
		t.Fatal("noncanonical path accepted")
	}
}

func TestCDRMetricsDisabledFailsClosed(t *testing.T) {
	scraper, err := newCDRMetricsScraper("", nil)
	if err != nil {
		t.Fatal(err)
	}
	recorder := httptest.NewRecorder()
	scraper.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/cdr/metrics", nil))
	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("disabled endpoint: got %d, want 503", recorder.Code)
	}
}

func TestCDRMetricsLiveSpool(t *testing.T) {
	path := os.Getenv("LUMINOR_LAB_CDR_METRICS_SOCKET")
	if path == "" {
		t.Skip("requires the private metrics socket of a prepared CDR spool")
	}
	dir := os.Getenv("CREDENTIALS_DIRECTORY")
	const credentialName = "cdr_metrics_token"
	if dir == "" {
		dir = t.TempDir()
		token := cdrMetricsTokenPrefix + strings.Repeat("ab", 32)
		if err := os.WriteFile(filepath.Join(dir, credentialName), []byte(token), 0600); err != nil {
			t.Fatal(err)
		}
	}
	credential, err := loadMetricsCredential(dir, credentialName, cdrMetricsTokenPrefix)
	if err != nil || credential == nil {
		t.Fatalf("could not load test collector credential: %v", err)
	}
	token, err := os.ReadFile(filepath.Join(dir, credentialName))
	if err != nil {
		t.Fatal(err)
	}
	defer clear(token)
	scraper, err := newCDRMetricsScraper(path, credential)
	if err != nil {
		t.Fatal(err)
	}
	handler := routes(nil, auth.Store{}, t.Context(), scrapeCredentials{cdr: scraper})
	request := httptest.NewRequest(http.MethodGet, "/api/v1/cdr/metrics", nil)
	request.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, request)
	if response.Code != http.StatusOK ||
		!strings.Contains(response.Body.String(), "luminor_sbc_cdr_admission_total{outcome=\"ack_sent\"} 1\n") ||
		!strings.Contains(response.Body.String(), "luminor_sbc_cdr_admission_total{outcome=\"queue_full\"} 1\n") ||
		!strings.Contains(response.Body.String(), "luminor_sbc_cdr_spool_pending_events 1\n") {
		t.Fatalf("unexpected live CDR snapshot: HTTP %d\n%s", response.Code, response.Body.String())
	}
	if path := os.Getenv("LUMINOR_LAB_CDR_METRICS_OUTPUT"); path != "" {
		if err := os.WriteFile(path, response.Body.Bytes(), 0600); err != nil {
			t.Fatal(err)
		}
	}
}
