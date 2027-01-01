package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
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

func loadNetworkTransitionTLS(management managementTLS, address string) (managementTLS, error) {
	if address == "" {
		return managementTLS{}, nil
	}
	ip, err := netip.ParseAddr(address)
	if err != nil || !ip.IsGlobalUnicast() || ip.Is4In6() || ip.Zone() != "" || management.address == "" {
		return managementTLS{}, errors.New("a transição de rede exige um endereço HTTPS adicional concreto")
	}
	additional := net.JoinHostPort(ip.String(), "8080")
	if management.address == additional {
		return managementTLS{}, errors.New("os endereços HTTPS da transição devem ser distintos")
	}
	certificate, err := tls.LoadX509KeyPair(management.cert, management.key)
	if err != nil {
		return managementTLS{}, err
	}
	leaf, err := x509.ParseCertificate(certificate.Certificate[0])
	if err != nil {
		return managementTLS{}, err
	}
	primary, _, _ := net.SplitHostPort(management.address)
	if leaf.VerifyHostname(ip.String()) != nil || leaf.VerifyHostname(primary) != nil {
		return managementTLS{}, errors.New("o certificado HTTPS não cobre os dois endereços da transição de rede")
	}
	return managementTLS{address: additional, cert: management.cert, key: management.key}, nil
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
