package main

import (
	"crypto/sha256"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestActivationPolicyRequiresTLSAndRemoteSource(t *testing.T) {
	code := strings.Repeat("a", 64)
	policy := activationPolicy{codeDigest: sha256.Sum256([]byte(code)), source: netip.MustParseAddr("192.168.56.50")}
	for _, tt := range []struct {
		name, url, addr, code string
		want                  bool
	}{
		{"direct", "https://192.168.56.20:8080", "192.168.56.50:60000", code, true},
		{"http", "http://192.168.56.20:8080", "192.168.56.50:60000", code, false},
		{"loopback", "https://192.168.56.20:8080", "127.0.0.1:60000", code, false},
		{"different source", "https://192.168.56.20:8080", "192.168.56.51:60000", code, false},
		{"missing code", "https://192.168.56.20:8080", "192.168.56.50:60000", "", false},
		{"incorrect code", "https://192.168.56.20:8080", "192.168.56.50:60000", strings.Repeat("b", 64), false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			request := httptest.NewRequest("POST", tt.url, nil)
			request.RemoteAddr = tt.addr
			request.Header.Set("X-Forwarded-For", "192.168.56.50")
			if got := policy.permitsLogin(request, tt.code); got != tt.want {
				t.Fatalf("permitsLogin = %v, want %v", got, tt.want)
			}
			if !policy.allowsSource(request) {
				response := httptest.NewRecorder()
				initialPasswordHandler(auth.Store{}, policy)(response, request)
				if response.Code != 401 {
					t.Fatalf("password change from disallowed source returned %d", response.Code)
				}
			}
		})
	}
}

func TestManagementActivationSource(t *testing.T) {
	dir := t.TempDir()
	code := strings.Repeat("a", 64)
	if err := os.WriteFile(filepath.Join(dir, "initial_activation_code"), []byte(code), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tt := range []struct {
		name, listener, source string
		wantErr, anySource     bool
	}{
		{"legacy loopback", "", "", false, false},
		{"public default", "8.8.8.8", "", false, true},
		{"public explicit", "8.8.8.8", "any", false, true},
		{"private explicit allow", "10.203.94.1", "any", false, true},
		{"private with source", "10.203.94.1", "10.203.94.2", false, false},
		{"private without source", "10.203.94.1", "", true, false},
		{"wildcard listener", "0.0.0.0", "any", true, false},
		{"invalid source", "8.8.8.8", "bad", true, false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			tls, err := loadManagementTLS(dir, tt.listener, tt.source)
			if (err != nil) != tt.wantErr || tls.policy.anySource != tt.anySource {
				t.Fatalf("loadManagementTLS: error %v, anySource %v", err, tls.policy.anySource)
			}
			if !tt.anySource {
				return
			}
			for _, remote := range []string{"198.51.100.15:50001", "203.0.113.22:50002", "10.203.94.1:50003"} {
				request := httptest.NewRequest(http.MethodPost, "https://"+tls.address, nil)
				request.RemoteAddr = remote
				if !tls.policy.permitsLogin(request, code) || tls.policy.permitsLogin(request, "bad") {
					t.Fatal("HTTPS must require the activation code regardless of source")
				}
				request.TLS = nil
				if tls.policy.permitsLogin(request, code) {
					t.Fatal("activation must require TLS")
				}
			}
		})
	}
}

func TestInitialAccessWithPostgreSQL(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_INITIAL_ACCESS_DSN")
	if dsn == "" {
		t.Skip("configure a disposable PostgreSQL database with a pending admin and the Alpha API role")
	}
	pool, err := pgxpool.New(t.Context(), dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := auth.Store{Pool: pool}
	code := strings.Repeat("a", 64)
	policy := activationPolicy{codeDigest: sha256.Sum256([]byte(code)), anySource: true}
	handler := routesWithActivation(nil, store, t.Context(), scrapeCredentials{}, policy)
	call := func(method, path, source, token, body string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, "https://192.168.56.20:8080/api/v1/"+path, strings.NewReader(body))
		request.RemoteAddr = source + ":60000"
		request.Header.Set("Authorization", "Bearer "+token)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		return response
	}
	check := func(response *httptest.ResponseRecorder, want int) {
		t.Helper()
		if response.Code != want {
			t.Fatalf("response status %d, wanted %d", response.Code, want)
		}
	}
	login := func(source, password, activation string) *httptest.ResponseRecorder {
		time.Sleep(260 * time.Millisecond)
		body, err := json.Marshal(map[string]string{
			"username": "admin", "password": password, "activation_code": activation,
		})
		if err != nil {
			t.Fatal(err)
		}
		return call(http.MethodPost, "auth/login", source, "", string(body))
	}
	readLogin := func(response *httptest.ResponseRecorder) auth.Login {
		t.Helper()
		check(response, http.StatusOK)
		var session auth.Login
		if err := json.Unmarshal(response.Body.Bytes(), &session); err != nil {
			t.Fatal(err)
		}
		return session
	}

	const source = "198.51.100.15"
	check(login(source, "luminor", ""), http.StatusUnauthorized)
	check(login("203.0.113.22", "luminor", strings.Repeat("b", 64)), http.StatusUnauthorized)
	initial := readLogin(login(source, "luminor", code))
	other := readLogin(login("203.0.113.22", "luminor", code))
	previous := readLogin(login(source, "luminor", code))
	if !initial.PasswordChangeRequired || !other.PasswordChangeRequired {
		t.Fatal("expected activation-only session")
	}
	legacyDigest := sha256.Sum256([]byte(initial.Token))
	var legacyTokenAccepted bool
	err = pool.QueryRow(t.Context(), `
		SELECT EXISTS (
			SELECT FROM luminor.sessions s JOIN luminor.users u ON u.id = s.user_id
			WHERE s.token_hash = $1 AND s.revoked_at IS NULL
				AND s.expires_at > CURRENT_TIMESTAMP AND u.enabled
				AND s.created_at >= u.password_changed_at
		)`, legacyDigest[:]).Scan(&legacyTokenAccepted)
	if err != nil || legacyTokenAccepted {
		t.Fatalf("legacy session authorization was not denied (error %v, accepted %v)", err, legacyTokenAccepted)
	}
	check(call(http.MethodPost, "auth/logout", source, previous.Token, ""), http.StatusNoContent)
	check(call(http.MethodGet, "users", source, initial.Token, ""), http.StatusUnauthorized)
	check(call(http.MethodPost, "auth/totp/setup", source, initial.Token, "{}"), http.StatusUnauthorized)
	check(call(http.MethodPost, "auth/initial-password", source, previous.Token,
		`{"password":"primeira frase longa de teste"}`), http.StatusUnauthorized)
	if _, err := pool.Exec(t.Context(), "UPDATE luminor.users SET password_change_required = false WHERE username = 'admin'"); err == nil {
		t.Fatal("the API database role can modify a user directly")
	}

	type attempt struct {
		password string
		result   *httptest.ResponseRecorder
	}
	changes := make(chan attempt, 2)
	for index, password := range []string{"primeira frase longa de teste", "segunda frase longa de teste"} {
		token := []string{initial.Token, other.Token}[index]
		go func() {
			body, _ := json.Marshal(map[string]string{"password": password})
			result := call(http.MethodPost, "auth/initial-password", source, token, string(body))
			changes <- attempt{password: password, result: result}
		}()
	}
	winner := <-changes
	loser := <-changes
	if winner.result.Code != http.StatusOK {
		winner, loser = loser, winner
	}
	check(loser.result, http.StatusUnauthorized)
	active := readLogin(winner.result)
	if active.PasswordChangeRequired || active.Token == initial.Token || active.Token == other.Token {
		t.Fatal("activation must replace the initial session")
	}
	check(call(http.MethodGet, "users", source, active.Token, ""), http.StatusOK)
	check(call(http.MethodGet, "users", source, initial.Token, ""), http.StatusUnauthorized)
	check(call(http.MethodPost, "auth/logout", source, other.Token, ""), http.StatusUnauthorized)
	check(login(source, "luminor", code), http.StatusUnauthorized)
	check(login(source, loser.password, ""), http.StatusUnauthorized)
	check(login("192.168.56.51", winner.password, ""), http.StatusOK)
}
