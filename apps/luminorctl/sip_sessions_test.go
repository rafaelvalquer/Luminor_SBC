package main

import (
	"bytes"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func TestReadSIPSessionPage(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != sipsessions.APIPath ||
			r.URL.Query().Get("limit") != "1" || r.URL.Query().Get("cursor") != "next" ||
			r.Header.Get("Authorization") != "Bearer fixture" {
			t.Error("unexpected SIP inventory request")
		}
		_, _ = io.WriteString(w, `{"version":1,"legs":[{"call_key":"1.2","call_id":"sip-call","direction":"egress","state":"early","from_uri":"sip:a@local.test","to_uri":"sip:b@local.test","age_seconds":4}],"next_cursor":""}`)
	}))
	defer server.Close()
	page, status, err := readSIPSessions(t.Context(), server.URL+sipsessions.APIPath, "fixture", sipsessions.Query{Limit: 1, Cursor: "next"})
	if err != nil || status != 200 || len(page.Legs) != 1 || page.Legs[0].CallID != "sip-call" {
		t.Fatalf("unexpected response: %+v, HTTP %d, %v", page, status, err)
	}
	var out bytes.Buffer
	if err := renderSIPSessions(&out, page); err != nil || !strings.Contains(out.String(), `Call-ID "sip-call"`) || !strings.Contains(out.String(), "idade 4 s") {
		t.Fatalf("unexpected inventory text: %s, %v", &out, err)
	}
}
