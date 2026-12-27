package main

import (
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func TestAgentInventoryRetainsInstanceOffsets(t *testing.T) {
	body := `{"calls":["same-id","same-id"],"limit":128,"limit_reached":false,"instances":[{"set_id":43,"offset":0,"count":1,"limit":64,"limit_reached":false},{"set_id":44,"offset":1,"count":1,"limit":64,"limit_reached":false}]}`
	client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/v1/media/sessions" {
			t.Fatalf("incorrect agent endpoint: %s", r.URL.Path)
		}
		return &http.Response{StatusCode: http.StatusOK, Body: io.NopCloser(strings.NewReader(body))}, nil
	})}
	var got media.SessionList
	if status, err := agentRequest(t.Context(), client, "/v1/media/sessions", &got); status != http.StatusOK || err != nil ||
		len(got.Calls) != 2 || len(got.Instances) != 2 || got.Instances[1].SetID != 44 || got.Instances[1].Offset != 1 {
		t.Fatalf("agent inventory = %+v, status=%d, err=%v", got, status, err)
	}
	body += strings.Repeat(" ", maxAgentResponse)
	if _, err := agentRequest(t.Context(), client, "/v1/media/sessions", &got); err == nil {
		t.Fatal("proxy accepted an oversized inventory")
	}
}
