package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func TestSIPInventoryHTTP(t *testing.T) {
	for _, tc := range []struct {
		name         string
		query        string
		body         string
		agentStatus  int
		wantStatus   int
		wantRequests int
	}{
		{"page", "?limit=1&cursor=previous", `{"version":1,"legs":[],"next_cursor":"next"}`, 200, 200, 1},
		{"invalid query", "?limit=0", "", 200, 400, 0},
		{"expired", "?limit=1&cursor=previous", `{"error":"native detail"}`, 409, 409, 1},
		{"unexpected expiry", "?limit=1", `{}`, 409, 503, 1},
		{"old agent", "?limit=1", "not found", 404, 503, 1},
		{"unavailable", "?limit=1", `{"error":"native detail"}`, 503, 503, 1},
		{"missing legs", "?limit=1", `{"version":1,"next_cursor":""}`, 200, 503, 1},
		{"missing cursor", "?limit=1", `{"version":1,"legs":[]}`, 200, 503, 1},
		{"too large", "?limit=1", strings.Repeat(" ", sipsessions.MaxPageBytes+1), 200, 503, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			requests := 0
			client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
				requests++
				if r.Method != http.MethodGet || r.URL.Path != sipsessions.AgentPath || r.URL.Query().Get("limit") != "1" ||
					r.Header.Get("Authorization") != "" {
					t.Fatal("unexpected request to agent")
				}
				return &http.Response{StatusCode: tc.agentStatus, Body: io.NopCloser(strings.NewReader(tc.body))}, nil
			})}
			request := httptest.NewRequest(http.MethodGet, sipsessions.APIPath+tc.query, nil)
			request.Header.Set("Authorization", "Bearer fixture")
			response := httptest.NewRecorder()
			sipSessions(client).ServeHTTP(response, request)
			if response.Code != tc.wantStatus || requests != tc.wantRequests || response.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("unexpected HTTP %d, requests %d: %s", response.Code, requests, response.Body.String())
			}
			if strings.Contains(response.Body.String(), "native detail") {
				t.Fatal("response exposed upstream details")
			}
		})
	}
}

func TestSIPInventoryRequiresSession(t *testing.T) {
	client := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
		t.Fatal("unauthenticated request reached Node Agent")
		return nil, nil
	})}
	request := httptest.NewRequest(http.MethodGet, sipsessions.APIPath, nil)
	response := httptest.NewRecorder()
	routes(client, auth.Store{}, t.Context(), scrapeCredentials{}).ServeHTTP(response, request)
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("expected HTTP 401, got %d", response.Code)
	}
}
