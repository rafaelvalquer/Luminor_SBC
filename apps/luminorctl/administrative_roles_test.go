package main

import (
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestAdministrativePolicyProjection(t *testing.T) {
	const response = `[
		{"name":"viewer","permissions":[]},
		{"name":"admin","permissions":["users:manage","synthetic-private-grant","config:deploy"],"username":"synthetic-private-user"},
		{"name":"synthetic-private-role","permissions":["system:read"]}
	]`
	policy, err := decodeAdministrativePolicy([]byte(response))
	if err != nil || policy.State != "observed" || len(policy.Roles) != 2 || policy.OtherRoles == nil || *policy.OtherRoles != 1 {
		t.Fatalf("projeção incorreta: %+v, %v", policy, err)
	}
	got, err := json.Marshal(policy)
	if err != nil || strings.Contains(string(got), "synthetic-private") ||
		policy.Roles[0].Name != "admin" || policy.Roles[0].OtherPermissions != 1 ||
		strings.Join(policy.Roles[0].Permissions, ",") != "config:deploy,users:manage" ||
		policy.Roles[1].Permissions == nil {
		t.Fatalf("projeção incorreta: %s (%v)", got, err)
	}
	for _, malformed := range []string{
		`null`, `{"roles":[]}`, `[{"name":"admin","permissions":null}]`,
		`[{"name":"admin","permissions":[]},{"name":"admin","permissions":[]}]`,
		`[{"name":"admin","permissions":["system:read","system:read"]}]`,
	} {
		if result, err := decodeAdministrativePolicy([]byte(malformed)); err == nil || result != nil {
			t.Fatalf("aceitou corpo inválido: %s", malformed)
		}
	}
}

func TestAdministrativePolicyHTTP(t *testing.T) {
	const secret = "synthetic-private-session"
	token := filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(token, []byte(secret+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	var requests atomic.Int32
	for _, tc := range []struct {
		status int
		body   string
		state  string
	}{
		{200, `[{"name":"admin","permissions":["users:manage"]}]`, "observed"},
		{200, "garbage", "invalid_response"},
		{200, strings.Repeat("a", 16<<10+1), "unavailable"},
		{401, secret, "unauthorized"},
		{403, secret, "forbidden"},
		{503, secret, "unavailable"},
		{307, secret, "unavailable"},
	} {
		t.Run(fmt.Sprintf("%d_%s", tc.status, tc.state), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/follow" || r.URL.Path != "/api/v1/roles" ||
					r.Method != http.MethodGet || r.Header.Get("Authorization") != "Bearer "+secret {
					t.Error("requisição inesperada")
				}
				requests.Add(1)
				if tc.status == 307 {
					w.Header().Set("Location", "/follow")
				}
				w.WriteHeader(tc.status)
				_, _ = w.Write([]byte(tc.body))
			}))
			defer server.Close()
			before := requests.Load()
			result, err := observeAdministrativePolicy(t.Context(), server.URL+"/api/v1/roles", token)
			if result == nil || result.State != tc.state || (err == nil) != (tc.state == "observed") ||
				requests.Load() != before+1 || tc.state != "observed" && result.OtherRoles != nil || err != nil && strings.Contains(err.Error(), secret) {
				t.Fatalf("resultado: %+v, %v", result, err)
			}
		})
	}
	result, err := observeAdministrativePolicy(t.Context(), "unused", filepath.Join(t.TempDir(), "absent"))
	if err == nil || result.State != "credential_unavailable" {
		t.Fatalf("credencial ausente: %+v, %v", result, err)
	}
}
