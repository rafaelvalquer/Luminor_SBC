package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

type rejectedProfile struct {
	diagnostics []configuration.CompilerDiagnostic
}

func (*rejectedProfile) Error() string { return configuration.CompilerRejectedMessage }

func compileDraft(ctx context.Context, client *http.Client, profile []byte) (string, error) {
	request, err := http.NewRequestWithContext(ctx, http.MethodPost,
		"http://localhost/v1/config/compile", bytes.NewReader(profile))
	if err != nil {
		return "", err
	}
	request.Header.Set("Content-Type", "application/json")
	response, err := client.Do(request)
	if err != nil {
		return "", err
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusUnprocessableEntity {
		return "", &rejectedProfile{diagnostics: configuration.ReadCompilerDiagnostics(response.Body)}
	}
	if response.StatusCode != http.StatusOK {
		return "", errors.New("compiler service unavailable")
	}
	data, err := io.ReadAll(io.LimitReader(response.Body, configuration.MaxArtifactBytes+1))
	if err != nil || len(data) == 0 || len(data) > configuration.MaxArtifactBytes || !utf8.Valid(data) {
		return "", errors.New("engine artifact unavailable")
	}
	return string(data), nil
}

func registerConfiguration(router chi.Router, client *http.Client, identity auth.Store) {
	store := configuration.Store{Pool: identity.Pool}
	deploy := router.With(requirePermission(identity, "config:deploy"))
	deploy.Post("/api/v1/config/publish", requestDeployment(store, "publish"))
	deploy.Post("/api/v1/config/rollback", requestDeployment(store, "rollback"))
	write := router.With(requirePermission(identity, "config:write"))
	write.Post("/api/v1/config/drafts", func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			Description         string          `json:"description"`
			Profile             json.RawMessage `json:"profile"`
			TariffCSV           *string         `json:"tariff_csv"`
			RoutingBaseRevision *int64          `json:"routing_base_revision_id"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, configuration.MaxProfileBytes+2*maxTariffCSVBytes+4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid draft request"})
			return
		}
		description := strings.TrimSpace(input.Description)
		if count := utf8.RuneCountInString(description); count < 1 || count > 200 ||
			strings.ContainsRune(description, 0) || len(input.Profile) < 2 ||
			len(input.Profile) > configuration.MaxProfileBytes || input.Profile[0] != '{' {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "description and profile are required"})
			return
		}
		var profile map[string]any
		profileDecoder := json.NewDecoder(bytes.NewReader(input.Profile))
		profileDecoder.UseNumber()
		if err := profileDecoder.Decode(&profile); err != nil {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid profile"})
			return
		}
		if input.RoutingBaseRevision != nil {
			if *input.RoutingBaseRevision <= 0 {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid routing base revision"})
				return
			}
			ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
			base, err := store.Get(ctx, *input.RoutingBaseRevision)
			cancel()
			switch {
			case errors.Is(err, configuration.ErrNotFound):
				jsonResponse(w, http.StatusNotFound, map[string]string{"error": "routing base revision not found"})
				return
			case err != nil:
				jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
				return
			}
			if diagnostic := invalidRoutePriority(profile, base.Profile); diagnostic != nil {
				jsonResponse(w, http.StatusUnprocessableEntity, configuration.CompilerRejection{
					Error: configuration.CompilerRejectedMessage, Diagnostics: []configuration.CompilerDiagnostic{*diagnostic},
				})
				return
			}
		}
		if input.TariffCSV != nil {
			if err := importTariffCSV(profile, *input.TariffCSV); err != nil {
				jsonResponse(w, http.StatusUnprocessableEntity, map[string]string{"error": err.Error()})
				return
			}
		}
		canonical, err := json.Marshal(profile)
		if err != nil || len(canonical) > configuration.MaxProfileBytes {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid profile"})
			return
		}
		artifact, err := compileDraft(r.Context(), client, canonical)
		var rejection *rejectedProfile
		if errors.As(err, &rejection) {
			jsonResponse(w, http.StatusUnprocessableEntity, configuration.CompilerRejection{
				Error:       rejection.Error(),
				Diagnostics: rejection.diagnostics,
			})
			return
		}
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler service unavailable"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		revision, err := store.Create(ctx, user.ID, description, canonical, artifact)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
			return
		}
		jsonResponse(w, http.StatusCreated, revision)
	})

	write.Post("/api/v1/config/validate", func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			RevisionID int64 `json:"revision_id"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || input.RevisionID <= 0 || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid revision ID"})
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
		request, err := http.NewRequestWithContext(r.Context(), http.MethodPost,
			"http://localhost/v1/config/validate", bytes.NewReader(draft.Profile))
		if err != nil {
			jsonResponse(w, http.StatusInternalServerError, map[string]string{"error": "validation request unavailable"})
			return
		}
		request.Header.Set("Content-Type", "application/json")
		request.Header.Set("X-Luminor-Artifact-SHA256", draft.OpenSIPSSHA256)
		result, status := "unavailable", http.StatusServiceUnavailable
		validationClient := *client
		validationClient.Timeout = configuration.OpenSIPSValidationTimeout + time.Second
		if response, err := validationClient.Do(request); err == nil {
			response.Body.Close()
			switch response.StatusCode {
			case http.StatusOK:
				result, status = "approved", http.StatusOK
			case http.StatusUnprocessableEntity:
				result, status = "rejected", http.StatusUnprocessableEntity
			case http.StatusConflict:
				result, status = "artifact_changed", http.StatusConflict
			}
		}
		ctx, cancel = context.WithTimeout(context.WithoutCancel(r.Context()), 2*time.Second)
		defer cancel()
		entry, err := store.RecordValidation(ctx, input.RevisionID, user.ID, result)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "validation storage unavailable"})
			return
		}
		jsonResponse(w, status, entry)
	})

	read := router.With(requirePermission(identity, "config:read"))
	read.Get("/api/v1/config/egress-proxy-health", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		jsonResponse(w, http.StatusOK, readEgressProxyHealth(r.Context(), identity))
	})
	read.Post("/api/v1/routing/simulate", simulateRouting(store, client, "simulate"))
	read.Post("/api/v1/routing/simulate-v2", simulateRouting(store, client, "simulate-v2"))
	read.Post("/api/v1/routing/simulate-headers", simulateRouting(store, client, "simulate-headers"))
	read.Get("/api/v1/config/deployments", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		state, err := store.GetDeploymentState(ctx)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "deployment storage unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, state)
	})
	read.Get("/api/v1/config/deployments/{id}", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id, err := strconv.ParseInt(chi.URLParam(r, "id"), 10, 64)
		if err != nil || id <= 0 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid deployment ID"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		deployment, err := store.GetDeployment(ctx, id)
		switch {
		case errors.Is(err, configuration.ErrNotFound):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "deployment not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "deployment storage unavailable"})
		default:
			jsonResponse(w, http.StatusOK, deployment)
		}
	})
	read.Get("/api/v1/config/versions/{id}/compare", func(w http.ResponseWriter, r *http.Request) {
		targetID, targetErr := strconv.ParseInt(chi.URLParam(r, "id"), 10, 64)
		baseID, baseErr := strconv.ParseInt(r.URL.Query().Get("base"), 10, 64)
		if targetErr != nil || baseErr != nil || targetID <= 0 || baseID <= 0 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid revision ID"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		base, err := store.Get(ctx, baseID)
		if err == nil {
			var target configuration.Draft
			target, err = store.Get(ctx, targetID)
			if err == nil {
				jsonResponse(w, http.StatusOK, configuration.Compare(base, target))
				return
			}
		}
		if errors.Is(err, configuration.ErrNotFound) {
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "revision not found"})
			return
		}
		jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
	})
	read.Get("/api/v1/config/versions/{id}/validations", func(w http.ResponseWriter, r *http.Request) {
		id, err := strconv.ParseInt(chi.URLParam(r, "id"), 10, 64)
		if err != nil || id <= 0 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid revision ID"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		entries, err := store.Validations(ctx, id)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "validation storage unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, entries)
	})
	read.Get("/api/v1/config/versions", func(w http.ResponseWriter, r *http.Request) {
		var before int64
		if r.URL.Query().Has("before") {
			var err error
			before, err = strconv.ParseInt(r.URL.Query().Get("before"), 10, 64)
			if err != nil || before <= 0 {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid before cursor"})
				return
			}
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		revisions, err := store.List(ctx, before)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, revisions)
	})
	read.Get("/api/v1/config/versions/{id}", func(w http.ResponseWriter, r *http.Request) {
		id, err := strconv.ParseInt(chi.URLParam(r, "id"), 10, 64)
		if err != nil || id <= 0 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid revision ID"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		draft, err := store.Get(ctx, id)
		switch {
		case errors.Is(err, configuration.ErrNotFound):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "revision not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "draft storage unavailable"})
		default:
			jsonResponse(w, http.StatusOK, draft)
		}
	})
}

func requestDeployment(store configuration.Store, operation string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			RevisionID        int64           `json:"revision_id"`
			RestartAuthorized bool            `json:"restart_authorized"`
			ExpectedActiveID  json.RawMessage `json:"expected_active_deployment_id"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || input.RevisionID <= 0 || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid deployment request"})
			return
		}
		var expectedActiveID *int64
		if len(input.ExpectedActiveID) != 0 &&
			(json.Unmarshal(input.ExpectedActiveID, &expectedActiveID) != nil || expectedActiveID == nil || *expectedActiveID < 0) {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid deployment generation"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		deployment, err := store.RequestDeployment(ctx, input.RevisionID, user.ID, operation, input.RestartAuthorized, expectedActiveID)
		switch {
		case errors.Is(err, configuration.ErrActiveDeploymentChanged):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error(), "code": "active_deployment_changed"})
		case errors.Is(err, configuration.ErrRC2MediaDraft):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error(), "code": "rc2_media_draft"})
		case errors.Is(err, configuration.ErrDeploymentUnavailable):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error()})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "deployment storage unavailable"})
		default:
			jsonResponse(w, http.StatusAccepted, deployment)
		}
	}
}
