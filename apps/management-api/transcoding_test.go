package main

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestTranscodingInstancesRequiresAuthorizationBeforeAgent(t *testing.T) {
	client := &http.Client{Transport: compilerTestTransport(func(*http.Request) (*http.Response, error) {
		t.Fatal("unauthenticated diagnostics reached the agent")
		return nil, nil
	})}
	handler := routes(client, auth.Store{}, t.Context(), scrapeCredentials{})
	recorder := httptest.NewRecorder()
	handler.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/media/transcoding/instances", nil))
	if recorder.Code != http.StatusUnauthorized {
		t.Fatalf("transcoding diagnostics returned %d without authorization", recorder.Code)
	}
}
