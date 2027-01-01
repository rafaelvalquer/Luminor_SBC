package main

import (
	"crypto/sha256"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestInitialPasswordChangeRequiresTLS(t *testing.T) {
	request := httptest.NewRequest(http.MethodPost, "http://192.168.56.20:8080/api/v1/auth/initial-password", nil)
	request.Header.Set("X-Forwarded-Proto", "https")
	response := httptest.NewRecorder()
	initialPasswordHandler(auth.Store{})(response, request)
	if response.Code != http.StatusUnauthorized {
		t.Fatalf("password change over HTTP returned %d", response.Code)
	}
}

func TestManagementTLSWithoutActivationCredential(t *testing.T) {
	dir := t.TempDir()
	for _, tt := range []struct {
		name, listener, wantAddress string
		wantErr                     bool
	}{
		{"loopback profile", "", "", false},
		{"public listener", "8.8.8.8", "8.8.8.8:8080", false},
		{"private listener", "10.203.94.1", "10.203.94.1:8080", false},
		{"wildcard listener", "0.0.0.0", "", true},
		{"IPv6 listener", "2001:db8::1", "", true},
		{"loopback listener", "127.0.0.1", "", true},
		{"malformed listener", "example.invalid", "", true},
	} {
		t.Run(tt.name, func(t *testing.T) {
			tls, err := loadManagementTLS(dir, tt.listener)
			if (err != nil) != tt.wantErr || tls.address != tt.wantAddress {
				t.Fatalf("loadManagementTLS: error %v, address %q", err, tls.address)
			}
			if tt.wantAddress != "" && (tls.cert != filepath.Join(dir, "management_cert") ||
				tls.key != filepath.Join(dir, "management_key")) {
				t.Fatal("wrong management TLS credential paths")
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
	handler := routes(nil, store, t.Context(), scrapeCredentials{})
	callFrom := func(scheme, method, path, source, token, body string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(method, scheme+"://192.168.56.20:8080/api/v1/"+path, strings.NewReader(body))
		request.RemoteAddr = source + ":60000"
		request.Header.Set("Authorization", "Bearer "+token)
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, request)
		return response
	}
	call := func(method, path, source, token, body string) *httptest.ResponseRecorder {
		return callFrom("https", method, path, source, token, body)
	}
	check := func(response *httptest.ResponseRecorder, want int) {
		t.Helper()
		if response.Code != want {
			t.Fatalf("response status %d, wanted %d", response.Code, want)
		}
	}
	login := func(source, password string) *httptest.ResponseRecorder {
		time.Sleep(260 * time.Millisecond)
		body, err := json.Marshal(map[string]string{
			"username": "admin", "password": password,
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
	check(callFrom("http", http.MethodPost, "auth/login", source, "",
		`{"username":"admin","password":"luminor"}`), http.StatusUnauthorized)
	check(login("203.0.113.22", "senha incorreta"), http.StatusUnauthorized)
	initial := readLogin(login(source, "luminor"))
	other := readLogin(login("203.0.113.22", "luminor"))
	previous := readLogin(login("192.168.56.51", "luminor"))
	if !initial.PasswordChangeRequired || !other.PasswordChangeRequired {
		t.Fatal("expected session limited to the initial password change")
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
			result := call(http.MethodPost, "auth/initial-password", "198.51.100.23", token, string(body))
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
		t.Fatal("password change must replace the initial session")
	}
	check(call(http.MethodGet, "users", source, active.Token, ""), http.StatusOK)
	check(call(http.MethodGet, "users", source, initial.Token, ""), http.StatusUnauthorized)
	check(call(http.MethodPost, "auth/logout", source, other.Token, ""), http.StatusUnauthorized)
	check(login(source, "luminor"), http.StatusUnauthorized)
	check(login(source, loser.password), http.StatusUnauthorized)
	check(login("192.168.56.51", winner.password), http.StatusOK)
}
