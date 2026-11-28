package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func registerUsers(router chi.Router, store auth.Store) {
	router.Get("/api/v1/users", func(w http.ResponseWriter, r *http.Request) {
		query := r.URL.Query()
		after := int64(0)
		limit := 25
		if query.Has("after") {
			value, err := strconv.ParseInt(query.Get("after"), 10, 64)
			if err != nil || value < 0 {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid after cursor"})
				return
			}
			after = value
		}
		if query.Has("limit") {
			value, err := strconv.Atoi(query.Get("limit"))
			if err != nil || value < 1 || value > 100 {
				jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "limit must be 1–100"})
				return
			}
			limit = value
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		page, err := store.Users(ctx, after, limit)
		if err != nil {
			authError(w, err)
			return
		}
		jsonResponse(w, http.StatusOK, page)
	})

	creates := make(chan struct{}, 2)
	router.Post("/api/v1/users", func(w http.ResponseWriter, r *http.Request) {
		actor, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			Username string `json:"username"`
			Role     string `json:"role"`
			Password string `json:"password"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid user request"})
			return
		}
		select {
		case creates <- struct{}{}:
			defer func() { <-creates }()
		default:
			w.Header().Set("Retry-After", "1")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "user provisioning busy"})
			return
		}
		password := []byte(input.Password)
		defer clear(password)
		ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
		defer cancel()
		user, err := store.CreateUser(ctx, actor.ID, input.Username, input.Role, password)
		switch {
		case errors.Is(err, auth.ErrInvalidUser):
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		case errors.Is(err, auth.ErrUserExists):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error()})
		case err != nil:
			authError(w, err)
		default:
			jsonResponse(w, http.StatusCreated, user)
		}
	})

	router.Get("/api/v1/roles", func(w http.ResponseWriter, r *http.Request) {
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		roles, err := store.Roles(ctx)
		if err != nil {
			authError(w, err)
			return
		}
		jsonResponse(w, http.StatusOK, roles)
	})
}
