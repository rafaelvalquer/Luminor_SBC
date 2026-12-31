package main

import (
	"context"
	"encoding/json"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func registerSIPSessions(router chi.Router, client *http.Client, store auth.Store) {
	router.With(requirePermission(store, sipsessions.Permission)).Get(sipsessions.APIPath, sipSessions(client))
}

func sipSessions(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		query, err := sipsessions.ParseQuery(r.URL.RawQuery)
		if err != nil {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid SIP inventory page query"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), time.Second)
		defer cancel()
		var body json.RawMessage
		status, err := agentRequestWithLimit(ctx, client, sipsessions.AgentPath+"?"+query.Encode(), &body,
			sipsessions.MaxPageBytes, http.StatusConflict)
		if err == nil && status == http.StatusConflict && query.Cursor != "" {
			jsonResponse(w, http.StatusConflict, map[string]string{"error": "SIP inventory cursor expired"})
			return
		}
		var page sipsessions.Page
		if err != nil || status != http.StatusOK || json.Unmarshal(body, &page) != nil || !page.ValidFor(query) {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP inventory unavailable"})
			return
		}
		data, err := json.Marshal(page)
		if err != nil || len(data)+1 > sipsessions.MaxPageBytes {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP inventory unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, json.RawMessage(data))
	}
}
