package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func TestSIPSessionsHandler(t *testing.T) {
	page := sipsessions.Page{Version: 1, Legs: []sipsessions.Leg{}, NextCursor: "next"}
	for _, tc := range []struct {
		name, rawQuery string
		page           sipsessions.Page
		err            error
		status         int
		queries        int
	}{
		{name: "continue sparse page", rawQuery: "?limit=2&cursor=first", page: page, status: http.StatusOK, queries: 1},
		{name: "generation changed", rawQuery: "?cursor=first", err: sipsessions.ErrCursorExpired, status: http.StatusConflict, queries: 1},
		{name: "malformed query", rawQuery: "?cursor=one&cursor=two", status: http.StatusBadRequest},
		{name: "unknown option", rawQuery: "?method=ignored", status: http.StatusBadRequest},
		{name: "source unavailable", err: errors.New("private native failure"), status: http.StatusServiceUnavailable, queries: 1},
		{name: "missing page", status: http.StatusServiceUnavailable, queries: 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			queries := 0
			handler := sipSessionsHandler(func(_ context.Context, query sipsessions.Query) (sipsessions.Page, error) {
				queries++
				if tc.status == http.StatusOK && (query.Cursor != "first" || query.Limit != 2) {
					t.Errorf("requested page was altered: %+v", query)
				}
				return tc.page, tc.err
			})
			response := httptest.NewRecorder()
			handler(response, httptest.NewRequest(http.MethodGet, sipsessions.AgentPath+tc.rawQuery, nil))
			if response.Code != tc.status || queries != tc.queries || response.Header().Get("Cache-Control") != "no-store" {
				t.Fatalf("HTTP %d after %d queries, headers %v", response.Code, queries, response.Header())
			}
			if strings.Contains(response.Body.String(), "private native failure") {
				t.Fatal("native error exposed to the agent client")
			}
			if tc.status == http.StatusOK {
				var actual sipsessions.Page
				if err := json.Unmarshal(response.Body.Bytes(), &actual); err != nil || actual.NextCursor != "next" || actual.Legs == nil {
					t.Fatalf("unexpected page %s, %v", response.Body, err)
				}
			}
		})
	}
}
