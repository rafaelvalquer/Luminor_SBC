package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"regexp"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

var rc1Generation = regexp.MustCompile(`^[0-9a-f]{64}$`)

func registerRC1LabDeployment(router chi.Router, identity auth.Store) {
	store := configuration.Store{Pool: identity.Pool}
	deploy := router.With(requirePermission(identity, "config:deploy"))
	deploy.Post("/api/v1/config/rc1-lab/publish", requestRC1LabDeployment(store, "publish"))
	deploy.Post("/api/v1/config/rc1-lab/rollback", requestRC1LabDeployment(store, "rollback"))
}

func requestRC1LabDeployment(store configuration.Store, operation string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input configuration.RC1Request
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || input.ExpectedActiveID <= 0 ||
			!rc1Generation.MatchString(input.TargetGeneration) || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid RC.1 deployment request"})
			return
		}
		if !input.RestartAuthorized {
			jsonResponse(w, http.StatusConflict, map[string]string{"error": "RC.1 requires restart authorization"})
			return
		}

		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		deployment, err := store.RequestRC1Deployment(ctx, user.ID, operation, input)
		switch {
		case errors.Is(err, configuration.ErrActiveDeploymentChanged):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error(), "code": "active_deployment_changed"})
		case errors.Is(err, configuration.ErrDeploymentUnavailable):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error()})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "deployment storage unavailable"})
		default:
			jsonResponse(w, http.StatusAccepted, deployment)
		}
	}
}
