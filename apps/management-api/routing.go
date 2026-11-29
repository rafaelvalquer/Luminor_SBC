package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func simulateRouting(store configuration.Store, client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var input struct {
			RevisionID int64  `json:"revision_id"`
			Inbound    string `json:"inbound"`
			Number     string `json:"number"`
			At         string `json:"at,omitempty"`
			CallID     string `json:"call_id,omitempty"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || input.RevisionID <= 0 ||
			input.Inbound == "" || len(input.Inbound) > 32 || input.Number == "" || len(input.Number) > 20 ||
			decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid simulation request"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		draft, err := store.Get(ctx, input.RevisionID)
		cancel()
		if errors.Is(err, configuration.ErrNotFound) {
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "revision not found"})
			return
		}
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
			return
		}
		query := url.Values{"inbound": {input.Inbound}, "number": {input.Number}}
		if input.At != "" {
			query.Set("at", input.At)
		}
		if input.CallID != "" {
			query.Set("call_id", input.CallID)
		}
		request, err := http.NewRequestWithContext(r.Context(), http.MethodPost,
			"http://localhost/v1/routing/simulate?"+query.Encode(), bytes.NewReader(draft.Profile))
		if err != nil {
			jsonResponse(w, http.StatusInternalServerError, map[string]string{"error": "simulation request unavailable"})
			return
		}
		response, err := client.Do(request)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation service unavailable"})
			return
		}
		defer response.Body.Close()
		switch response.StatusCode {
		case http.StatusOK:
		case http.StatusBadRequest, http.StatusUnprocessableEntity:
			jsonResponse(w, response.StatusCode, map[string]string{"error": "simulation input or profile rejected"})
			return
		default:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation service unavailable"})
			return
		}
		data, err := io.ReadAll(io.LimitReader(response.Body, configuration.MaxArtifactBytes+1))
		var hashes struct {
			Profile  string `json:"profile_sha256"`
			Artifact string `json:"artifact_sha256"`
		}
		if err != nil || len(data) > configuration.MaxArtifactBytes || json.Unmarshal(data, &hashes) != nil ||
			hashes.Profile == "" || hashes.Artifact == "" {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation result unavailable"})
			return
		}
		if hashes.Profile != draft.ProfileSHA256 || hashes.Artifact != draft.OpenSIPSSHA256 {
			jsonResponse(w, http.StatusConflict, map[string]string{"error": "simulated artifact differs from revision"})
			return
		}
		jsonResponse(w, http.StatusOK, struct {
			RevisionID int64           `json:"revision_id"`
			Decision   json.RawMessage `json:"decision"`
		}{RevisionID: draft.ID, Decision: data})
	}
}
