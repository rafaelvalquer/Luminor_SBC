package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"path/filepath"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

type activationPolicy struct {
	codeDigest [sha256.Size]byte
	source     netip.Addr
}

type managementTLS struct {
	address string
	cert    string
	key     string
	policy  activationPolicy
}

func loadManagementTLS(directory, address, source string) (managementTLS, error) {
	if address == "" && source == "" {
		return managementTLS{}, nil
	}
	listenIP, listenErr := netip.ParseAddr(address)
	sourceIP, sourceErr := netip.ParseAddr(source)
	if listenErr != nil || sourceErr != nil || !managementIP(listenIP) || !managementIP(sourceIP) ||
		listenIP == sourceIP || directory == "" {
		return managementTLS{}, errors.New("management requires explicit listener and client IPv4 addresses")
	}
	rawCode, err := os.ReadFile(filepath.Join(directory, "initial_activation_code"))
	if err != nil {
		return managementTLS{}, err
	}
	defer clear(rawCode)
	code := bytes.TrimSpace(rawCode)
	if len(code) != 64 {
		return managementTLS{}, errors.New("invalid activation credential length")
	}
	var decoded [32]byte
	defer clear(decoded[:])
	if _, err := hex.Decode(decoded[:], code); err != nil {
		return managementTLS{}, errors.New("invalid activation credential encoding")
	}
	return managementTLS{
		address: net.JoinHostPort(listenIP.String(), "8080"),
		cert:    filepath.Join(directory, "management_cert"),
		key:     filepath.Join(directory, "management_key"),
		policy:  activationPolicy{codeDigest: sha256.Sum256(code), source: sourceIP},
	}, nil
}

func managementIP(address netip.Addr) bool {
	return address.Is4() && address.IsGlobalUnicast() && address.IsPrivate()
}

func (p activationPolicy) allowsSource(r *http.Request) bool {
	if r.TLS == nil || !p.source.IsValid() {
		return false
	}
	host, _, err := net.SplitHostPort(r.RemoteAddr)
	actual, parseErr := netip.ParseAddr(host)
	return err == nil && parseErr == nil && actual == p.source
}

func (p activationPolicy) permitsLogin(r *http.Request, code string) bool {
	if len(code) != 64 || !p.allowsSource(r) {
		return false
	}
	digest := sha256.Sum256([]byte(code))
	return subtle.ConstantTimeCompare(digest[:], p.codeDigest[:]) == 1
}

func initialPasswordHandler(store auth.Store, policy activationPolicy) http.HandlerFunc {
	active := make(chan struct{}, 2)
	return func(w http.ResponseWriter, r *http.Request) {
		if !policy.allowsSource(r) {
			authError(w, auth.ErrUnauthorized)
			return
		}
		select {
		case active <- struct{}{}:
			defer func() { <-active }()
		default:
			w.Header().Set("Retry-After", "1")
			jsonResponse(w, http.StatusTooManyRequests, map[string]string{"error": "activation rate limit exceeded"})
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
