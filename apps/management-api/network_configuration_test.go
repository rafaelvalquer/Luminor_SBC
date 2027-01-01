package main

import (
	"context"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestNetworkAdministrationRBACAndExecutorBoundary(t *testing.T) {
	forwards := 0
	executor := &http.Client{Transport: compilerTestTransport(func(request *http.Request) (*http.Response, error) {
		forwards++
		if request.URL.Path == "/v1/configuration" {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("{\"writable\":true,\"configuration\":{\"interfaces\":[],\"routes\":[]}}"))}, nil
		}
		if request.URL.Path != "/v1/configuration/apply" || request.Header.Get("X-Luminor-Network-Actor") != "42" || request.Header.Get("Authorization") != "" {
			t.Fatalf("unexpected executor request: %s %v", request.URL.Path, request.Header)
		}
		return &http.Response{StatusCode: 202, Body: io.NopCloser(strings.NewReader("{}"))}, nil
	})}
	agent := &http.Client{Transport: compilerTestTransport(func(request *http.Request) (*http.Response, error) {
		if request.URL.Path != "/v1/network/observed" {
			t.Fatal(request.URL.Path)
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("{\"interfaces\":[],\"routes\":[]}"))}, nil
	})}
	router := chi.NewRouter()
	registerNetworkConfiguration(router, agent, executor, func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			role := r.Header.Get("Authorization")
			if role == "" {
				w.WriteHeader(401)
				return
			}
			next.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), principalKey{}, auth.Principal{ID: 42, Role: role})))
		})
	})
	normal := "{\"revision\":\"a\",\"configuration\":{\"interfaces\":[],\"routes\":[]}}"
	cases := []struct {
		method, path, role, body string
		status, calls            int
		contains                 string
	}{
		{"GET", "", "", "", 401, 0, ""},
		{"POST", "/apply", "", "", 401, 0, ""},
		{"GET", "", "operator", "", 200, 1, "\"writable\":false"},
		{"POST", "/apply", "operator", normal, 403, 0, "administradores"},
		{"POST", "/apply", "admin", normal[:len(normal)-1] + ",\"command\":\"uname\"}", 400, 0, "inválida"},
		{"POST", "/apply", "admin", normal, 202, 1, ""},
	}
	for _, tc := range cases {
		before := forwards
		r := httptest.NewRequest(tc.method, networkConfigurationPath+tc.path, strings.NewReader(tc.body))
		r.Header.Set("Authorization", tc.role)
		r.Header.Set("X-Luminor-Network-Actor", "999")
		w := httptest.NewRecorder()
		router.ServeHTTP(w, r)
		if w.Code != tc.status || forwards-before != tc.calls || !strings.Contains(w.Body.String(), tc.contains) {
			t.Errorf("%s %s %s: got HTTP %d, calls %d, body %s", tc.role, tc.method, tc.path, w.Code, forwards-before, w.Body.String())
		}
	}
}
