package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestLinuxMetricsCredentialAndExposition(t *testing.T) {
	payload := `{"cpu":{"user":11,"idle":22,"io_wait":7},"memory":{"total_bytes":8192,"available_bytes":4096},` +
		`"interfaces":[{"name":"edge\\\"0","receive_bytes":9007199254740993,"transmit_bytes":66}]}`
	token := systemMetricsTokenPrefix + strings.Repeat("ab", 32)
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "system_metrics_token"), []byte(token), 0600); err != nil {
		t.Fatal(err)
	}
	credential, err := loadMetricsCredential(dir, "system_metrics_token", systemMetricsTokenPrefix)
	if err != nil || credential == nil {
		t.Fatal("test collector did not load")
	}
	status := http.StatusOK
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/v1/system/statistics" || r.Header.Get("Authorization") != "" {
			t.Fatal("unexpected agent request")
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(payload))}, nil
	})}
	handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{system: credential})
	request := func(path string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodGet, path, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, r)
		return response
	}
	response := request("/api/v1/system/metrics")
	if response.Code != 200 || !strings.HasPrefix(response.Header().Get("Content-Type"), "text/plain; version=0.0.4") {
		t.Fatalf("unexpected Linux scrape: %d %s", response.Code, response.Body.String())
	}
	for _, line := range []string{
		`luminor_sbc_linux_cpu_ticks_total{mode="idle"} 22`,
		`# TYPE luminor_sbc_linux_cpu_iowait_ticks gauge`,
		`luminor_sbc_linux_cpu_iowait_ticks 7`,
		`luminor_sbc_linux_memory_available_bytes 4096`,
		`luminor_sbc_linux_network_bytes_total{interface="edge\\\"0",direction="receive"} 9007199254740993`,
	} {
		if !strings.Contains(response.Body.String(), line+"\n") {
			t.Errorf("missing %q in %s", line, response.Body.String())
		}
	}
	for _, path := range []string{"/api/v1/media/metrics", "/api/v1/media/metrics/stream", "/api/v1/network/interfaces"} {
		if response := request(path); response.Code != 401 {
			t.Errorf("%s accepted the Linux collector, HTTP %d", path, response.Code)
		}
	}
	status = http.StatusServiceUnavailable
	if response := request("/api/v1/system/metrics"); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
		t.Fatalf("an unavailable agent returned a Linux sample: %d %s", response.Code, response.Body.String())
	}
	status = http.StatusOK
	for _, incomplete := range []string{
		`{"memory":{"total_bytes":8192},"interfaces":[{"name":"lo"}]}`,
		`{"cpu":{},"memory":{"total_bytes":8192},"interfaces":[]}`,
	} {
		payload = incomplete
		if response := request("/api/v1/system/metrics"); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
			t.Fatalf("an incomplete response returned a Linux sample: %d %s", response.Code, response.Body.String())
		}
	}
}
