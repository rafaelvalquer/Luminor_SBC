package main

import (
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
)

func TestCompileDraftRejection(t *testing.T) {
	const field = "routing_v2.routes[0].match"
	for _, test := range []struct {
		name  string
		body  string
		count int
	}{
		{"structured", `{"error":"profile rejected by compiler","diagnostics":[{"field":"` + field + `","code":"invalid_route_plan","message":"choose a source"}]}`, 1},
		{"malformed", `{"error":"profile rejected by compiler","diagnostics":[{"field":"routes","code":"invalid_routes", "message":"secret at /tmp/profile"}]}`, 0},
		{"legacy", `{"error":"profile rejected by compiler"}`, 0},
	} {
		t.Run(test.name, func(t *testing.T) {
			client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
				if r.Method != http.MethodPost || r.URL.Path != "/v1/config/compile" {
					t.Fatalf("unexpected compiler request: %s %s", r.Method, r.URL.Path)
				}
				return &http.Response{
					StatusCode: http.StatusUnprocessableEntity,
					Body:       io.NopCloser(strings.NewReader(test.body)),
				}, nil
			})}
			artifact, err := compileDraft(t.Context(), client, []byte(`{}`))
			var rejection *rejectedProfile
			if artifact != "" || !errors.As(err, &rejection) || rejection.Error() != "profile rejected by compiler" {
				t.Fatalf("expected legacy rejection, got %q and %v", artifact, err)
			}
			if len(rejection.diagnostics) != test.count {
				t.Fatalf("unexpected diagnostics: %+v", rejection.diagnostics)
			}
			if test.count > 0 && rejection.diagnostics[0].Field != field {
				t.Fatalf("unexpected field: %s", rejection.diagnostics[0].Field)
			}
		})
	}
}

type compilerTestTransport func(*http.Request) (*http.Response, error)

func (transport compilerTestTransport) RoundTrip(request *http.Request) (*http.Response, error) {
	return transport(request)
}
