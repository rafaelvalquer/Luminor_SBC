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

func TestLoadMetricsCredential(t *testing.T) {
	token := metricsTokenPrefix + strings.Repeat("ab", 32)
	directory := t.TempDir()
	for _, absent := range []string{"", directory} {
		if credential, err := loadMetricsCredential(absent, "metrics_token", metricsTokenPrefix); credential != nil || err != nil {
			t.Fatal("metrics credential must be optional")
		}
	}
	path := filepath.Join(directory, "metrics_token")
	for _, test := range []struct {
		name, data string
		valid      bool
	}{
		{"no newline", token, true},
		{"LF", token + "\n", true},
		{"CRLF", token + "\r\n", true},
		{"empty", "", false},
		{"wrong prefix", strings.Repeat("a", len(token)), false},
		{"short", token[:len(token)-1], false},
		{"non-hex", token[:len(token)-1] + "g", false},
		{"uppercase", metricsTokenPrefix + strings.Repeat("AB", 32), false},
		{"leading space", " " + token, false},
		{"trailing space", token + " ", false},
		{"double newline", token + "\n\n", false},
		{"oversized", token + "\r\n" + strings.Repeat("a", 4096), false},
	} {
		t.Run(test.name, func(t *testing.T) {
			if err := os.WriteFile(path, []byte(test.data), 0600); err != nil {
				t.Fatal(err)
			}
			credential, err := loadMetricsCredential(directory, "metrics_token", metricsTokenPrefix)
			if (err == nil) != test.valid || (credential != nil) != test.valid {
				t.Fatalf("unexpected credential status: present = %t, error = %v", credential != nil, err)
			}
		})
	}
}

func TestMetricsCredentialOnlyAuthorizesScrape(t *testing.T) {
	token := metricsTokenPrefix + strings.Repeat("ab", 32)
	directory := t.TempDir()
	if err := os.WriteFile(filepath.Join(directory, "metrics_token"), []byte(token+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	credential, err := loadMetricsCredential(directory, "metrics_token", metricsTokenPrefix)
	if err != nil || credential == nil {
		t.Fatal("test credential did not load")
	}
	visited := 0
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/v1/media/statistics" || r.Header.Get("Authorization") != "" {
			t.Fatal("unexpected request to the agent")
		}
		visited++
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"sessions":1}`))}, nil
	})}
	const metrics = "/api/v1/media/metrics"
	for _, test := range []struct {
		name, method, path, bearer string
		collector                  *metricsCredential
		want                       int
	}{
		{"scrape", "GET", metrics, token, credential, 200},
		{"not configured", "GET", metrics, token, nil, 401},
		{"invalid token", "GET", metrics, token[:len(token)-1] + "a", credential, 401},
		{"query ignored", "GET", metrics + "?token=" + token, "", credential, 401},
		{"method scope", "POST", metrics, token, credential, 405},
		{"stream scope", "GET", metrics + "/stream", token, credential, 401},
		{"session scope", "GET", "/api/v1/media/sessions", token, credential, 401},
		{"Linux metrics scope", "GET", "/api/v1/system/metrics", token, credential, 401},
		{"network scope", "GET", "/api/v1/network/interfaces", token, credential, 401},
		{"revision scope", "GET", "/api/v1/config/versions", token, credential, 401},
		{"logout scope", "POST", "/api/v1/auth/logout", token, credential, 401},
	} {
		t.Run(test.name, func(t *testing.T) {
			before := visited
			handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{media: test.collector})
			request := httptest.NewRequest(test.method, test.path, nil)
			if test.bearer != "" {
				request.Header.Set("Authorization", "Bearer "+test.bearer)
			}
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, request)
			if response.Code != test.want || (visited > before) != (test.want == 200) {
				t.Fatalf("HTTP %d, expected %d, agent reached = %t", response.Code, test.want, visited > before)
			}
		})
	}
}
