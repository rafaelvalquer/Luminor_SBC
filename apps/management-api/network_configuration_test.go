package main

import (
	"context"
	"crypto/tls"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestNetworkConfirmationUsesActualTLSListener(t *testing.T) {
	for _, secure := range []bool{true, false} {
		r := httptest.NewRequest(http.MethodPost, "/api/v1/network/configuration/confirm", nil)
		r.Host = "203.0.113.44:8080"
		r.Header.Set("X-Luminor-Network-Local-Address", "203.0.113.44")
		r.Header.Set("X-Luminor-Network-Management-Targets", "203.0.113.44")
		if secure {
			r.TLS = &tls.ConnectionState{}
		}
		ctx := context.WithValue(r.Context(), http.LocalAddrContextKey, &net.TCPAddr{IP: net.ParseIP("192.0.2.5"), Port: 8080})
		ctx = context.WithValue(ctx, networkManagementTargetsKey{}, "192.0.2.4 192.0.2.5")
		client := &http.Client{Transport: compilerTestTransport(func(forwarded *http.Request) (*http.Response, error) {
			address, targets := "", ""
			if secure {
				address, targets = "192.0.2.5", "192.0.2.4 192.0.2.5"
			}
			if forwarded.Header.Get("X-Luminor-Network-Local-Address") != address ||
				forwarded.Header.Get("X-Luminor-Network-Management-Targets") != targets {
				t.Errorf("metadados de confirmação incorretos para HTTPS=%v", secure)
			}
			return &http.Response{StatusCode: 204, Body: http.NoBody}, nil
		})}
		response, err := networkExecutorRequest(client, r.WithContext(ctx), http.MethodPost, "/confirm", nil, 42)
		if err != nil {
			t.Fatal(err)
		}
		response.Body.Close()
	}
}

func TestNetworkAdministrationRBACAndExecutorBoundary(t *testing.T) {
	forwards := 0
	executor := &http.Client{Transport: compilerTestTransport(func(request *http.Request) (*http.Response, error) {
		forwards++
		if request.URL.Path == "/v1/configuration" {
			return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("{\"writable\":true,\"dns\":{\"writable\":true,\"servers\":[\"1.1.1.1\"]},\"configuration\":{\"interfaces\":[],\"routes\":[]}}"))}, nil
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
		{"GET", "", "operator", "", 200, 1, "\"dns\":{\"writable\":false"},
		{"GET", "", "admin", "", 200, 1, "\"dns\":{\"writable\":true"},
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
