package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"path/filepath"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

type managementTLS struct {
	address string
	cert    string
	key     string
}

func loadManagementTLS(directory, address string) (managementTLS, error) {
	if address == "" {
		return managementTLS{}, nil
	}
	listenIP, err := netip.ParseAddr(address)
	if err != nil || !listenIP.Is4() || !listenIP.IsGlobalUnicast() || directory == "" {
		return managementTLS{}, errors.New("management requires a concrete IPv4 listener")
	}
	return managementTLS{
		address: net.JoinHostPort(listenIP.String(), "8080"),
		cert:    filepath.Join(directory, "management_cert"),
		key:     filepath.Join(directory, "management_key"),
	}, nil
}

func initialPasswordHandler(store auth.Store) http.HandlerFunc {
	active := make(chan struct{}, 2)
	return func(w http.ResponseWriter, r *http.Request) {
		if r.TLS == nil {
			authError(w, auth.ErrUnauthorized)
			return
		}
		select {
		case active <- struct{}{}:
			defer func() { <-active }()
		default:
			w.Header().Set("Retry-After", "1")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "password change rate limit exceeded"})
			return
		}
		var input struct {
			Password string `json:"password"`
		}
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4096))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&input); err != nil || decoder.Decode(&struct{}{}) != io.EOF {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid password change request"})
			return
		}
		password := []byte(input.Password)
		defer clear(password)
		ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
		defer cancel()
		login, err := store.ChangeInitialPassword(ctx, bearerToken(r), password)
		if errors.Is(err, auth.ErrInvalidPassword) {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
			return
		}
		if err != nil {
			authError(w, err)
			return
		}
		jsonResponse(w, http.StatusOK, login)
	}
}
