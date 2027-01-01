package main

import (
	"context"
	"crypto/tls"
	"io"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestSIPRegistrationBoundary(t *testing.T) {
	const secret = "registration-credential-fixture"
	const input = `{"user":"1000","auth_user":"auth-1000","password":"` + secret + `","expiry":120,"enabled":false}`
	requests := 0
	broker := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		requests++
		if r.URL.Path != "/v1/registrations/operator_a" || r.Header.Get("Authorization") != "" {
			t.Errorf("unexpected broker request: %s", r.URL.Path)
		}
		if r.Method == http.MethodPut {
			payload, _ := io.ReadAll(r.Body)
			want := input
			if requests == 3 {
				want = strings.TrimSuffix(want, "}") + `,"create_only":true}`
			}
			if string(payload) != want {
				t.Error("unexpected protected payload")
			}
		}
		return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader(
			`{"configured":true,"available":true,"user":"1000","auth_user":"auth-1000","expiry":120,"enabled":false,"status":"disabled","password":"` + secret + `"}`))}, nil
	})}
	write := func(_ context.Context, actor, expected int64, action func() error) error {
		if actor != 42 {
			t.Error("actor not sourced from authenticated principal")
		}
		if (requests == 2 && expected != 17) || (requests != 2 && expected != 0) {
			t.Errorf("unexpected deployment guard: %d", expected)
		}
		return action()
	}
	router := chi.NewRouter()
	router.Get(registrationPath, registrationHandler(broker, nil))
	router.Put(registrationPath, registrationHandler(broker, write))
	for _, tt := range []struct {
		method, path, body string
		https              bool
		status, forwards   int
	}{
		{http.MethodGet, "operator_a", "", true, 200, 1},
		{http.MethodPut, "operator_a", input, false, 426, 0},
		{http.MethodPut, "operator_a", strings.Replace(input, "120", "9", 1), true, 400, 0},
		{http.MethodPut, "operator_a", strings.Replace(input, "\"enabled\"", "\"registrar\"", 1), true, 400, 0},
		{http.MethodPut, "operator_a", strings.Replace(input, "false", "\"false\"", 1), true, 400, 0},
		{http.MethodPut, "operator_a", input, true, 200, 1},
		{http.MethodPut, "operator_a", strings.TrimSuffix(input, "}") + `,"expected_active_deployment_id":-1}`, true, 400, 0},
		{http.MethodPut, "operator_a", strings.TrimSuffix(input, "}") + `,"expected_active_deployment_id":17}`, true, 200, 1},
	} {
		before := requests
		req := httptest.NewRequest(tt.method, "/api/v1/sip/trunks/"+tt.path+"/registration", strings.NewReader(tt.body))
		if tt.https {
			req.TLS = &tls.ConnectionState{}
		}
		req = req.WithContext(context.WithValue(req.Context(), principalKey{}, auth.Principal{ID: 42, Role: "admin"}))
		result := httptest.NewRecorder()
		router.ServeHTTP(result, req)
		if result.Code != tt.status || requests-before != tt.forwards || strings.Contains(result.Body.String(), secret) ||
			result.Header().Get("Cache-Control") != "no-store" ||
			(tt.status == http.StatusOK && !strings.Contains(result.Body.String(), "\"enabled\":false")) {
			t.Errorf("%s: HTTP %d, requests %d, unexpected response or leaked credential", tt.method, result.Code, requests-before)
		}
	}
}

func TestRegistrationWriteDoesNotProceedDuringDeployment(t *testing.T) {
	broker := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
		t.Fatal("broker reached while a deployment is unresolved")
		return nil, nil
	})}
	router := chi.NewRouter()
	router.Put(registrationPath, registrationHandler(broker, func(context.Context, int64, int64, func() error) error {
		return configuration.ErrDeploymentUnavailable
	}))
	req := httptest.NewRequest(http.MethodPut, "https://sbc.invalid/api/v1/sip/trunks/operator_a/registration",
		strings.NewReader(`{"user":"1000","auth_user":"1000","expiry":120}`))
	req = req.WithContext(context.WithValue(req.Context(), principalKey{}, auth.Principal{ID: 42, Role: "admin"}))
	response := httptest.NewRecorder()
	router.ServeHTTP(response, req)
	if response.Code != http.StatusConflict {
		t.Fatalf("expected conflict, got %d", response.Code)
	}
}

func TestRegistrationReadDistinguishesMissingBrokerFromUnavailability(t *testing.T) {
	for _, scenario := range []struct {
		err    error
		reason string
	}{
		{fs.ErrNotExist, "not_provisioned"},
		{context.DeadlineExceeded, "runtime_unavailable"},
	} {
		t.Run(scenario.reason, func(t *testing.T) {
			broker := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
				return nil, scenario.err
			})}
			router := chi.NewRouter()
			router.Get(registrationPath, registrationHandler(broker, nil))
			result := httptest.NewRecorder()
			router.ServeHTTP(result, httptest.NewRequest(http.MethodGet, "/api/v1/sip/trunks/operator_a/registration", nil))
			if result.Code != http.StatusOK || !strings.Contains(result.Body.String(), scenario.reason) {
				t.Fatalf("expected %s, got HTTP %d %s", scenario.reason, result.Code, result.Body.String())
			}
		})
	}
}
