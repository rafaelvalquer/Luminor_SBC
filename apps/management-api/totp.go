package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func readTOTPInput(w http.ResponseWriter, r *http.Request, input any) bool {
	decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
		jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid TOTP request"})
		return false
	}
	return true
}

func registerTOTP(router chi.Router, store auth.Store) {
	setups := make(chan struct{}, 2)
	router.Post("/api/v1/auth/totp/setup", func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			Password string `json:"password"`
		}
		if !readTOTPInput(w, r, &input) {
			return
		}
		select {
		case setups <- struct{}{}:
			defer func() { <-setups }()
		default:
			w.Header().Set("Retry-After", "1")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "TOTP setup busy"})
			return
		}
		password := []byte(input.Password)
		defer clear(password)
		ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
		defer cancel()
		uri, err := store.BeginTOTP(ctx, user, password)
		switch {
		case errors.Is(err, auth.ErrMFAEnabled):
			jsonResponse(w, http.StatusConflict, map[string]string{"error": err.Error()})
		case err != nil:
			authError(w, err)
		default:
			jsonResponse(w, http.StatusCreated, map[string]string{"enrollment_uri": uri})
		}
	})
	router.Post("/api/v1/auth/totp/confirm", func(w http.ResponseWriter, r *http.Request) {
		user, ok := r.Context().Value(principalKey{}).(auth.Principal)
		if !ok {
			authError(w, auth.ErrUnauthorized)
			return
		}
		var input struct {
			OTP string `json:"otp"`
		}
		if !readTOTPInput(w, r, &input) {
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
		defer cancel()
		if err := store.ConfirmTOTP(ctx, user, input.OTP); err != nil {
			authError(w, err)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(http.StatusNoContent)
	})
}
