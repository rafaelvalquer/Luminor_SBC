package auth

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"regexp"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

var ErrUnauthorized = errors.New("invalid credentials or expired session")
var ErrForbidden = errors.New("permission denied")
var usernamePattern = regexp.MustCompile(`^[a-z][a-z0-9_.-]{2,63}$`)

type Principal struct {
	ID       int64  `json:"-"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

type Login struct {
	Token     string    `json:"access_token"`
	ExpiresAt time.Time `json:"expires_at"`
	User      Principal `json:"user"`
}

type Store struct {
	Pool *pgxpool.Pool
	TOTP *TOTP
}

func tokenDigest(token string) ([32]byte, error) {
	if len(token) != 43 {
		return [32]byte{}, ErrUnauthorized
	}
	decoded, err := base64.RawURLEncoding.Strict().DecodeString(token)
	if err != nil || len(decoded) != 32 {
		return [32]byte{}, ErrUnauthorized
	}
	defer clear(decoded)
	return sha256.Sum256([]byte(token)), nil
}

func (s Store) Login(ctx context.Context, username string, password []byte, otp string) (Login, error) {
	var login Login
	if !usernamePattern.MatchString(username) || len(password) == 0 || len(password) > MaxPasswordBytes {
		return login, ErrUnauthorized
	}
	var hash string
	err := s.Pool.QueryRow(ctx, `
		SELECT id, username, role_name, password_hash
		FROM luminor.users WHERE username = $1 AND enabled`, username).
		Scan(&login.User.ID, &login.User.Username, &login.User.Role, &hash)
	if errors.Is(err, pgx.ErrNoRows) {
		dummy := "$argon2id$v=19$" + passwordFormat + "$" + strings.Repeat("A", 22) + "$" + strings.Repeat("A", 43)
		_ = VerifyPassword(password, dummy)
		return login, ErrUnauthorized
	}
	if err != nil {
		return login, err
	}
	if !VerifyPassword(password, hash) {
		return login, ErrUnauthorized
	}
	var secret [32]byte
	if _, err := rand.Read(secret[:]); err != nil {
		return login, err
	}
	defer clear(secret[:])
	token := base64.RawURLEncoding.EncodeToString(secret[:])
	digest := sha256.Sum256([]byte(token))
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return login, err
	}
	defer tx.Rollback(context.Background())
	if err := lockIdentity(ctx, tx, login.User.ID); err != nil {
		return login, err
	}
	var sealed []byte
	var lastStep int64
	err = tx.QueryRow(ctx, `
		SELECT sealed_secret, last_step FROM luminor.user_totp
		WHERE user_id = $1 AND enabled_at IS NOT NULL`, login.User.ID).Scan(&sealed, &lastStep)
	if err == nil {
		step, verifyErr := s.TOTP.verify(login.User.ID, sealed, otp, lastStep, time.Now())
		if verifyErr != nil {
			return login, verifyErr
		}
		result, updateErr := tx.Exec(ctx, `
			UPDATE luminor.user_totp SET last_step = $2 WHERE user_id = $1 AND last_step < $2`,
			login.User.ID, step)
		if updateErr != nil {
			return login, updateErr
		}
		if result.RowsAffected() != 1 {
			return login, ErrUnauthorized
		}
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return login, err
	}
	err = tx.QueryRow(ctx, `
		WITH created AS (
			INSERT INTO luminor.sessions (token_hash, user_id, expires_at)
			SELECT $1, id, CURRENT_TIMESTAMP + INTERVAL '8 hours'
			FROM luminor.users WHERE id = $2 AND enabled AND password_hash = $3
			RETURNING user_id, expires_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type)
			SELECT user_id, 'auth.login' FROM created
		)
		SELECT expires_at FROM created`, digest[:], login.User.ID, hash).Scan(&login.ExpiresAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return login, ErrUnauthorized
	}
	if err != nil {
		return login, err
	}
	if err := tx.Commit(ctx); err != nil {
		return login, err
	}
	login.Token = token
	return login, nil
}

func (s Store) Authorize(ctx context.Context, token, permission string) (Principal, error) {
	var principal Principal
	digest, err := tokenDigest(token)
	if err != nil {
		return principal, err
	}
	var allowed bool
	err = s.Pool.QueryRow(ctx, `
		SELECT u.id, u.username, u.role_name, ($2 = '' OR EXISTS (
			SELECT 1 FROM luminor.role_permissions p
			WHERE p.role_name = u.role_name AND p.permission = $2
		))
		FROM luminor.sessions s JOIN luminor.users u ON u.id = s.user_id
		WHERE s.token_hash = $1 AND s.revoked_at IS NULL
		  AND s.expires_at > CURRENT_TIMESTAMP AND u.enabled
		  AND s.created_at >= u.password_changed_at`, digest[:], permission).
		Scan(&principal.ID, &principal.Username, &principal.Role, &allowed)
	if errors.Is(err, pgx.ErrNoRows) {
		return principal, ErrUnauthorized
	}
	if err != nil {
		return principal, err
	}
	if !allowed {
		return principal, ErrForbidden
	}
	return principal, nil
}

func (s Store) Revoke(ctx context.Context, token string) error {
	digest, err := tokenDigest(token)
	if err != nil {
		return err
	}
	_, err = s.Pool.Exec(ctx, `
		WITH revoked AS (
			UPDATE luminor.sessions SET revoked_at = CURRENT_TIMESTAMP
			WHERE token_hash = $1 AND revoked_at IS NULL
			RETURNING user_id
		)
		INSERT INTO luminor.audit_events (actor_id, event_type)
		SELECT user_id, 'auth.logout' FROM revoked`, digest[:])
	return err
}
