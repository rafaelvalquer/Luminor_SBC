package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipmetrics"
)

func TestSIPMetricsScopeAndAvailability(t *testing.T) {
	secret := sipMetricsTokenPrefix + strings.Repeat("ab", 32)
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "sip_metrics_token"), []byte(secret), 0600); err != nil {
		t.Fatal(err)
	}
	credential, err := loadMetricsCredential(dir, "sip_metrics_token", sipMetricsTokenPrefix)
	if err != nil || credential == nil {
		t.Fatal("test credential unavailable")
	}
	mediaSecret := metricsTokenPrefix + strings.Repeat("ab", 32)
	if err := os.WriteFile(filepath.Join(dir, "metrics_token"), []byte(mediaSecret), 0600); err != nil {
		t.Fatal(err)
	}
	mediaCredential, err := loadMetricsCredential(dir, "metrics_token", metricsTokenPrefix)
	if err != nil || mediaCredential == nil {
		t.Fatal("test media credential unavailable")
	}
	sample := make(sipmetrics.Sample)
	for _, metric := range sipmetrics.Metrics() {
		sample[metric.Name] = 2
	}
	requests := 0
	var malformed string
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/sip/statistics" || r.Header.Get("Authorization") != "" {
			t.Fatal("unexpected agent request")
		}
		requests++
		if malformed != "" {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(malformed))}, nil
		}
		body, err := json.Marshal(sample)
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(string(body)))}, err
	})}
	handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{sip: credential, media: mediaCredential})
	get := func(path, token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest(http.MethodGet, path, nil)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, r)
		return response
	}
	const sip = "/api/v1/sip/metrics"
	for _, test := range []struct{ path, token string }{
		{sip, ""}, {sip, mediaSecret}, {"/api/v1/media/metrics", secret},
		{"/api/v1/system/metrics", secret}, {"/api/v1/config/versions", secret},
	} {
		if response := get(test.path, test.token); response.Code != 401 {
			t.Errorf("unexpected HTTP %d for %s", response.Code, test.path)
		}
	}
	if requests != 0 {
		t.Fatal("unauthorized calls reached the agent")
	}
	response := get(sip, secret)
	if response.Code != 200 || !strings.Contains(response.Body.String(), "luminor_sbc_sip_tm_transactions_2xx_total 2\n") ||
		!strings.Contains(response.Body.String(), "# TYPE luminor_sbc_sip_tm_inuse_transactions gauge\n") ||
		!strings.Contains(response.Body.String(), "# TYPE luminor_sbc_sip_net_waiting_udp_bytes gauge\n") ||
		!strings.Contains(response.Body.String(), "luminor_sbc_sip_core_requests_dropped_total 2\n") ||
		!strings.Contains(response.Body.String(), "luminor_sbc_sip_script_routing_setup_bin_5ms_total 2\n") ||
		strings.Count(response.Body.String(), "# TYPE luminor_sbc_sip_rtp_relay_media_observations_") != 7 ||
		!strings.Contains(response.Body.String(), "# TYPE luminor_sbc_sip_rtp_relay_media_observations_evi_ok_total counter\n") ||
		!strings.Contains(response.Body.String(), "luminor_sbc_sip_rtp_relay_media_observations_evi_ok_total 2\n") {
		t.Fatalf("unexpected SIP exposition: %d %s", response.Code, response.Body.String())
	}
	delete(sample, "received_replies_total")
	if response := get(sip, secret); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
		t.Fatalf("incomplete sample exposed: %d %s", response.Code, response.Body.String())
	}
	sample["received_replies_total"] = 0
	if response := get(sip, secret); response.Code != 200 {
		t.Fatalf("legitimate zero counter rejected: %d", response.Code)
	}
	body, err := json.Marshal(sample)
	if err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{
		strings.Replace(string(body), `"received_replies_total":0`, `"received_replies_total":null`, 1),
		strings.Replace(string(body), `"received_replies_total":0`, `"received_replies_total":0,"received_replies_total":1`, 1),
	} {
		malformed = bad
		if response := get(sip, secret); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
			t.Fatalf("invalid sample exposed: %d %s", response.Code, response.Body.String())
		}
	}
	malformed = ""
	delete(sample, "routing_setup_discarded_window_total")
	if response := get(sip, secret); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
		t.Fatalf("partial routing group exposed: %d %s", response.Code, response.Body.String())
	}
	sample["routing_setup_discarded_window_total"] = 1
	delete(sample, "media_observations_evi_ok_total")
	if response := get(sip, secret); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
		t.Fatalf("partial media observation group exposed: %d %s", response.Code, response.Body.String())
	}
	for _, metric := range sipmetrics.Metrics() {
		if metric.Group == "rtp_relay" {
			delete(sample, metric.Name)
		}
	}
	for _, metric := range sipmetrics.Metrics() {
		if metric.Group == "core" || metric.Group == "net" {
			delete(sample, metric.Name)
		}
	}
	if response := get(sip, secret); response.Code != 200 || strings.Count(response.Body.String(), "# TYPE ") != 19 ||
		!strings.Contains(response.Body.String(), "luminor_sbc_sip_script_routing_setup_discarded_window_total 1\n") {
		t.Fatalf("TM plus routing scrape changed: %d %s", response.Code, response.Body.String())
	}
	for _, metric := range sipmetrics.Metrics() {
		if metric.Group == "script" {
			delete(sample, metric.Name)
		} else if metric.Group == "core" || metric.Group == "net" {
			sample[metric.Name] = 2
		}
	}
	if response := get(sip, secret); response.Code != 200 || strings.Count(response.Body.String(), "# TYPE ") != 17 {
		t.Fatalf("intake-only scrape changed: %d %s", response.Code, response.Body.String())
	}
	for _, metric := range sipmetrics.Metrics() {
		if metric.Group == "core" || metric.Group == "net" {
			delete(sample, metric.Name)
		}
	}
	if response := get(sip, secret); response.Code != 200 || strings.Count(response.Body.String(), "# TYPE luminor_sbc_sip_tm_") != 10 || strings.Count(response.Body.String(), "# TYPE ") != 10 {
		t.Fatalf("legacy exporter did not retain its previous series: %d %s", response.Code, response.Body.String())
	}
	sample["unexpected_statistic"] = 1
	if response := get(sip, secret); response.Code != 503 || strings.Contains(response.Body.String(), "# TYPE") {
		t.Fatalf("unknown statistic exposed: %d %s", response.Code, response.Body.String())
	}
}
