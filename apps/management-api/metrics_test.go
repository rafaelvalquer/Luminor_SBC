package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestMediaMetricsAuthentication(t *testing.T) {
	client := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
		t.Fatal("unauthenticated request reached the agent")
		return nil, nil
	})}
	handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{})
	for _, path := range []string{"/api/v1/media/metrics", "/api/v1/media/metrics/stream", "/api/v1/system/metrics"} {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, path, nil))
		if response.Code != http.StatusUnauthorized {
			t.Fatalf("%s returned %d without credentials", path, response.Code)
		}
	}
}

func TestMediaMetricsFormat(t *testing.T) {
	for _, test := range []struct {
		name, json string
		status     int
		want       int
	}{
		{"healthy", `{"sessions":1,"transcoded_media":2,"packets_per_second":3,"bytes_per_second":4,"relayed_packets":5,"relay_errors":6,"rejected_sessions":7,"calls":["test-call-id"]}`, 200, 200},
		{"offline", `{"error":"unavailable"}`, 503, 503},
		{"null", `null`, 200, 503},
		{"invalid", `{"sessions":"not-a-number"}`, 200, 503},
	} {
		t.Run(test.name, func(t *testing.T) {
			client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
				if r.Method != http.MethodGet || r.URL.Path != "/v1/media/statistics" {
					t.Fatalf("unexpected request: %s %s", r.Method, r.URL.Path)
				}
				return &http.Response{StatusCode: test.status, Body: io.NopCloser(strings.NewReader(test.json))}, nil
			})}
			response := httptest.NewRecorder()
			mediaMetrics(client).ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/api/v1/media/metrics", nil))
			body := response.Body.String()
			if response.Code != test.want || response.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("unexpected response: %d %s", response.Code, body)
			}
			if strings.Contains(body, "test-call-id") {
				t.Fatal("exposition contains an agent identifier")
			}
			if test.want != http.StatusOK {
				if strings.Contains(body, "# TYPE") {
					t.Fatal("unavailable scrape returned metric samples")
				}
				return
			}
			if !strings.HasPrefix(response.Header().Get("Content-Type"), "text/plain; version=0.0.4") {
				t.Fatalf("unexpected content type: %s", response.Header().Get("Content-Type"))
			}
			for _, expected := range []string{
				"# TYPE luminor_sbc_rtpengine_sessions gauge\nluminor_sbc_rtpengine_sessions 1\n",
				"# TYPE luminor_sbc_rtpengine_relayed_packets_total counter\nluminor_sbc_rtpengine_relayed_packets_total 5\n",
				"# TYPE luminor_sbc_rtpengine_rejected_sessions_total counter\nluminor_sbc_rtpengine_rejected_sessions_total 7\n",
			} {
				if !strings.Contains(body, expected) {
					t.Errorf("missing series %q from %s", expected, body)
				}
			}
		})
	}
}

func TestMediaMetricsKeepsRelayCountersIndependent(t *testing.T) {
	for _, sample := range []struct {
		json string
		want []string
	}{
		{
			`{"sessions":2,"relayed_packets":1000,"relay_errors":10,"rejected_sessions":11,"standard_totals":{"relayed_packets":500,"relay_errors":6,"rejected_sessions":7}}`,
			[]string{
				"luminor_sbc_rtpengine_sessions 2\n",
				"luminor_sbc_rtpengine_relayed_packets_total{relay=\"primary\"} 1000\n",
				"luminor_sbc_rtpengine_relayed_packets_total{relay=\"standard\"} 500\n",
			},
		},
		{
			`{"sessions":1,"relayed_packets":1010,"relay_errors":10,"rejected_sessions":11,"standard_totals":{"relayed_packets":10,"relay_errors":0,"rejected_sessions":0}}`,
			[]string{
				"luminor_sbc_rtpengine_sessions 1\n",
				"luminor_sbc_rtpengine_relayed_packets_total{relay=\"primary\"} 1010\n",
				"luminor_sbc_rtpengine_relayed_packets_total{relay=\"standard\"} 10\n",
				"luminor_sbc_rtpengine_relay_errors_total{relay=\"standard\"} 0\n",
				"luminor_sbc_rtpengine_rejected_sessions_total{relay=\"standard\"} 0\n",
			},
		},
	} {
		client := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader(sample.json))}, nil
		})}
		response := httptest.NewRecorder()
		mediaMetrics(client).ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/api/v1/media/metrics", nil))
		body := response.Body.String()
		if response.Code != http.StatusOK || strings.Contains(body, "\nluminor_sbc_rtpengine_relayed_packets_total ") {
			t.Fatalf("unexpected aggregate counter or response: %d %s", response.Code, body)
		}
		for _, expected := range sample.want {
			if !strings.Contains(body, expected) {
				t.Errorf("missing series %q from %s", expected, body)
			}
		}
	}
}
