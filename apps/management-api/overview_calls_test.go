package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func TestOverviewActiveCalls(t *testing.T) {
	ingress := sipsessions.Leg{CallKey: "call", CallID: "ingress", Direction: "ingress", State: "early", FromURI: "sip:a@lab", ToURI: "sip:b@lab"}
	egress := sipsessions.Leg{CallKey: "call", CallID: "egress", Direction: "egress", State: "confirmed", FromURI: "sip:a@lab", ToURI: "sip:b@lab"}
	retry := egress
	retry.CallID = "retry"
	unknown := ingress
	unknown.CallKey, unknown.State = "unobserved", "unknown"
	page := func(cursor string, legs ...sipsessions.Leg) sipsessions.Page {
		if legs == nil {
			legs = []sipsessions.Leg{}
		}
		return sipsessions.Page{Version: sipsessions.Version, Legs: legs, NextCursor: cursor}
	}
	for _, test := range []struct {
		name  string
		pages []sipsessions.Page
		want  int
	}{
		{"empty", []sipsessions.Page{page("")}, 0},
		{"unreachable", nil, -1},
		{"two legs and retry", []sipsessions.Page{page("", ingress, egress, retry)}, 1},
		{"stable pages", []sipsessions.Page{page("first", ingress), page("", egress), page("second", ingress), page("", egress)}, 1},
		{"mutating pages", []sipsessions.Page{page("first", ingress), page("", egress), page("second", ingress), page("", retry)}, -1},
		{"cursor cycle", []sipsessions.Page{page("first", ingress), page("second", egress), page("first", retry)}, -1},
		{"unknown call state", []sipsessions.Page{page("", ingress, unknown)}, -1},
	} {
		t.Run(test.name, func(t *testing.T) {
			var next atomic.Int32
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				index := int(next.Add(1)) - 1
				if index >= len(test.pages) || r.URL.Path != sipsessions.AgentPath {
					w.WriteHeader(http.StatusInternalServerError)
					return
				}
				_ = json.NewEncoder(w).Encode(test.pages[index])
			}))
			defer server.Close()
			client := &http.Client{Transport: overviewTestTransport{server.URL}}
			got, reachable := readOverviewActiveCalls(context.Background(), client)
			if reachable != (len(test.pages) > 0) {
				t.Fatalf("unexpected MI reachability %t", reachable)
			}
			if test.want < 0 {
				if got != nil {
					t.Fatalf("got %d from incomplete inventory", *got)
				}
			} else if got == nil || *got != test.want {
				t.Fatalf("unexpected total %v, want %d", got, test.want)
			}
		})
	}
}

type overviewTestTransport struct{ endpoint string }

func (t overviewTestTransport) RoundTrip(request *http.Request) (*http.Response, error) {
	forwarded, err := http.NewRequestWithContext(request.Context(), request.Method, t.endpoint+request.URL.RequestURI(), request.Body)
	if err != nil {
		return nil, err
	}
	return http.DefaultTransport.RoundTrip(forwarded)
}
