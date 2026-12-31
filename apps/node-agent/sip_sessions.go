package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"

	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func sipSessionsHandler(collect func(context.Context, sipsessions.Query) (sipsessions.Page, error)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		query, err := sipsessions.ParseQuery(r.URL.RawQuery)
		if err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid SIP inventory page query"})
			return
		}
		page, err := collect(r.Context(), query)
		if query.Cursor != "" && errors.Is(err, sipsessions.ErrCursorExpired) {
			writeJSON(w, http.StatusConflict, map[string]string{"error": "SIP inventory cursor expired"})
			return
		}
		if err != nil || !page.ValidFor(query) {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP inventory unavailable"})
			return
		}
		body, err := json.Marshal(page)
		if err != nil || len(body)+1 > sipsessions.MaxPageBytes {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP inventory unavailable"})
			return
		}
		writeJSON(w, http.StatusOK, json.RawMessage(body))
	}
}
