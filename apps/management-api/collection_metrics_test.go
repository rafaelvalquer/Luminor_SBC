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

func TestCollectionMetricsAuthorizationAndFailureExposition(t *testing.T) {
	const path = "/api/v1/system/collection/metrics"
	payload := `{"media":{"attempts":7,"failures":2},"linux":{"attempts":0,"failures":0}}`
	dir := t.TempDir()
	load := func(filename, prefix string) (string, *metricsCredential) {
		t.Helper()
		secret := prefix + strings.Repeat("c1", 32)
		if err := os.WriteFile(filepath.Join(dir, filename), []byte(secret), 0600); err != nil {
			t.Fatal(err)
		}
		credential, err := loadMetricsCredential(dir, filename, prefix)
		if err != nil || credential == nil {
			t.Fatal("test credential did not load", err)
		}
		return secret, credential
	}
	secret, collection := load("collection_metrics_token", collectionMetricsTokenPrefix)
	linuxSecret, linux := load("system_metrics_token", systemMetricsTokenPrefix)
	sipSecret, sip := load("sip_metrics_token", sipMetricsTokenPrefix)
	mediaSecret, media := load("metrics_token", metricsTokenPrefix)
	status, calls := http.StatusOK, 0
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		calls++
		if r.URL.Path != "/v1/system/collection/statistics" || r.Header.Get("Authorization") != "" {
			t.Fatalf("unexpected Agent request: %s %s", r.Method, r.URL.Path)
		}
		return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(payload))}, nil
	})}
	handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{collection: collection, system: linux, sip: sip, media: media})
	get := func(route, token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodGet, route, nil)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, r)
		return w
	}
	for _, token := range []string{"", linuxSecret, sipSecret, mediaSecret} {
		if result := get(path, token); result.Code != http.StatusUnauthorized || calls != 0 {
			t.Fatalf("unauthorized scrape reached the agent: HTTP %d, %d calls", result.Code, calls)
		}
	}
	for _, route := range []string{"/api/v1/system/metrics", "/api/v1/sip/metrics", "/api/v1/media/metrics"} {
		if response := get(route, secret); response.Code != http.StatusUnauthorized || calls != 0 {
			t.Fatalf("collection token reached %s: HTTP %d, %d calls", route, response.Code, calls)
		}
	}
	response := get(path, secret)
	body := response.Body.String()
	if response.Code != http.StatusOK || !strings.Contains(body, "# TYPE luminor_sbc_collection_failures_total counter\n") ||
		!strings.Contains(body, "luminor_sbc_collection_failures_total{source=\"media\"} 2\n") ||
		strings.Contains(body, `source="sip"`) {
		t.Fatalf("unexpected collection scrape: %d %s", response.Code, body)
	}
	payload = `{"media":{"attempts":0,"failures":0},"linux":{"attempts":0,"failures":0},"sip":{"attempts":9,"failures":3}}`
	response = get(path, secret)
	if response.Code != http.StatusOK || !strings.Contains(response.Body.String(), "luminor_sbc_collection_attempts_total{source=\"sip\"} 9\n") {
		t.Fatalf("missing SIP counters: %d %s", response.Code, response.Body.String())
	}
	for _, bad := range []string{
		`{"media":{"attempts":0,"failures":0}}`,
		`{"media":{"attempts":1},"linux":{"attempts":0,"failures":0}}`,
		`{"media":{"attempts":1,"failures":null},"linux":{"attempts":0,"failures":0}}`,
		`{"media":{"attempts":1,"failures":2},"linux":{"attempts":0,"failures":0}}`,
	} {
		payload = bad
		if response := get(path, secret); response.Code != http.StatusServiceUnavailable || strings.Contains(response.Body.String(), "# TYPE") {
			t.Fatalf("malformed sample exposed: %d %s", response.Code, response.Body.String())
		}
	}
	status = http.StatusNotFound
	if response := get(path, secret); response.Code != http.StatusServiceUnavailable {
		t.Fatalf("legacy Agent returned HTTP %d, want 503", response.Code)
	}
}
