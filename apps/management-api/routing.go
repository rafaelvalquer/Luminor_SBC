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

func simulateRouting(store configuration.Store, client *http.Client, operation string) http.HandlerFunc {
	previewHeaders := operation == "simulate-headers"
	routingV2 := operation == "simulate-v2"
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		var input struct {
			RevisionID int64           `json:"revision_id"`
			Inbound    string          `json:"inbound"`
			Number     string          `json:"number"`
			At         string          `json:"at,omitempty"`
			CallID     string          `json:"call_id,omitempty"`
			Message    string          `json:"message,omitempty"`
			NumberA    json.RawMessage `json:"number_a,omitempty"`
			NumberB    json.RawMessage `json:"number_b,omitempty"`
		}
		limit := 4096
		if previewHeaders {
			limit = configuration.MaxSIPPreviewJSON
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, int64(limit)))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || input.RevisionID <= 0 ||
			input.Inbound == "" || len(input.Inbound) > 32 ||
			decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid simulation request"})
			return
		}
		var numberA, numberB string
		if routingV2 {
			if input.Number != "" || input.Message != "" ||
				json.Unmarshal(input.NumberA, &numberA) != nil || json.Unmarshal(input.NumberB, &numberB) != nil ||
				numberA == "" || len(numberA) > configuration.MaxRoutingNumberBytes ||
				numberB == "" || len(numberB) > configuration.MaxRoutingNumberBytes {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid V2 simulation request"})
				return
			}
		} else if previewHeaders {
			invalidCaller := len(input.NumberA) != 0 && (input.Number == "" ||
				json.Unmarshal(input.NumberA, &numberA) != nil || numberA == "" ||
				len(numberA) > configuration.MaxRoutingNumberBytes)
			if len(input.Message) == 0 || len(input.Message) > configuration.MaxSIPPreviewBytes ||
				len(input.Number) > configuration.MaxRoutingNumberBytes || len(input.NumberB) != 0 ||
				invalidCaller || (input.CallID != "" && (input.Number == "" || len(input.CallID) > 255)) {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid header simulation request"})
				return
			}
		} else if input.Number == "" || len(input.Number) > configuration.MaxRoutingNumberBytes || input.Message != "" ||
			len(input.NumberA) != 0 || len(input.NumberB) != 0 {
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
		if routingV2 {
			query.Del("number")
			query.Set("number_b", numberB)
		}
		if numberA != "" {
			query.Set("number_a", numberA)
		}
		if input.At != "" {
			query.Set("at", input.At)
		}
		if input.CallID != "" {
			query.Set("call_id", input.CallID)
		}
		payload := []byte(draft.Profile)
		if previewHeaders {
			payload, err = json.Marshal(configuration.HeaderSimulationInput{Profile: draft.Profile, Message: input.Message})
			if err != nil {
				jsonResponse(w, http.StatusInternalServerError, map[string]string{"error": "simulation request unavailable"})
				return
			}
		}
		request, err := http.NewRequestWithContext(r.Context(), http.MethodPost,
			"http://localhost/v1/routing/"+operation+"?"+query.Encode(), bytes.NewReader(payload))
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
		case http.StatusUnprocessableEntity:
			if previewHeaders {
				var validation struct {
					Errors []string `json:"errors"`
				}
				if err := json.NewDecoder(io.LimitReader(response.Body, 4096)).Decode(&validation); err == nil && len(validation.Errors) != 0 {
					jsonResponse(w, http.StatusUnprocessableEntity, validation)
					return
				}
			}
			fallthrough
		case http.StatusBadRequest:
			jsonResponse(w, response.StatusCode, map[string]string{"error": "simulation input or profile rejected"})
			return
		default:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation service unavailable"})
			return
		}
		responseLimit := configuration.MaxArtifactBytes
		if previewHeaders {
			responseLimit = configuration.MaxSIPPreviewJSON
		}
		data, err := io.ReadAll(io.LimitReader(response.Body, int64(responseLimit)+1))
		var hashes struct {
			Profile  string `json:"profile_sha256"`
			Artifact string `json:"artifact_sha256"`
		}
		if err != nil || len(data) > responseLimit || json.Unmarshal(data, &hashes) != nil ||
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
