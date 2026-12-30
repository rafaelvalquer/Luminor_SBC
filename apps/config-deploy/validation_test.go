//go:build linux

package main

import (
	"context"
	"errors"
	"io"
	"net"
	"net/http"
	"path/filepath"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestValidateReportsNodeAgentStatus(t *testing.T) {
	draft := configuration.Draft{
		Revision: configuration.Revision{OpenSIPSSHA256: "expected-artifact"},
		Profile:  []byte(`{"listener":"192.168.56.20"}`),
	}
	for _, tc := range []struct {
		name   string
		status int
		want   string
	}{
		{name: "approved", status: http.StatusOK},
		{name: "artifact conflict", status: http.StatusConflict, want: "Node Agent declined the revision (HTTP 409)"},
		{name: "profile rejected", status: http.StatusUnprocessableEntity, want: "Node Agent declined the revision (HTTP 422)"},
		{name: "agent unavailable", status: http.StatusServiceUnavailable, want: "Node Agent declined the revision (HTTP 503)"},
		{name: "redirect refused", status: http.StatusFound, want: "Node Agent declined the revision (HTTP 302)"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			socket := filepath.Join(t.TempDir(), "agent.sock")
			listener, err := net.Listen("unix", socket)
			if err != nil {
				t.Fatal(err)
			}
			server := &http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method != http.MethodPost || r.URL.Path != "/v1/config/validate" {
					t.Errorf("unexpected request: %s %s", r.Method, r.URL.Path)
				}
				if got := r.Header.Get("X-Luminor-Artifact-SHA256"); got != draft.OpenSIPSSHA256 {
					t.Errorf("artifact hash = %q", got)
				}
				if body, err := io.ReadAll(r.Body); err != nil || string(body) != string(draft.Profile) {
					t.Errorf("expected the draft profile, read error: %v", err)
				}
				w.Header().Set("Location", "/other")
				w.WriteHeader(tc.status)
				_, _ = io.WriteString(w, "private diagnostic")
			})}
			go func() { _ = server.Serve(listener) }()
			t.Cleanup(func() { _ = server.Close() })

			err = validate(context.Background(), draft, socket)
			if tc.want == "" {
				if err != nil {
					t.Fatal(err)
				}
				return
			}
			if err == nil || err.Error() != tc.want {
				t.Fatalf("validate = %v, want %q", err, tc.want)
			}
		})
	}
}

func TestValidateReportsUnavailableSocketAndCanceledContext(t *testing.T) {
	socket := filepath.Join(t.TempDir(), "missing.sock")
	err := validate(context.Background(), configuration.Draft{}, socket)
	if err == nil || err.Error() != "cannot reach Node Agent validation socket" {
		t.Fatalf("validate for missing socket = %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	err = validate(ctx, configuration.Draft{}, socket)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("validate for canceled context = %v", err)
	}
}
