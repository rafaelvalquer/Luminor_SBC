package auth

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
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
var ErrInvalidPassword = errors.New("new password must be between 15 and 256 bytes")
var usernamePattern = regexp.MustCompile(`^[a-z][a-z0-9_.-]{2,63}$`)

type Principal struct {
	ID       int64  `json:"-"`
	Username string `json:"username"`
	Role     string `json:"role"`
}

type Login struct {
	Token                  string    `json:"access_token"`
	ExpiresAt              time.Time `json:"expires_at"`
	User                   Principal `json:"user"`
	PasswordChangeRequired bool      `json:"password_change_required,omitempty"`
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

func initialTokenDigest(token string) [32]byte {
	return sha256.Sum256([]byte("luminor-initial-password-v1:" + token))
}

func (s Store) Login(ctx context.Context, username string, password []byte, otp string) (Login, error) {
	return s.LoginWithInitialPassword(ctx, username, password, otp, false)
}

func newSessionToken() (string, [32]byte, error) {
	var secret [32]byte
	defer clear(secret[:])
	if _, err := rand.Read(secret[:]); err != nil {
		return "", [32]byte{}, err
	}
	token := base64.RawURLEncoding.EncodeToString(secret[:])
	return token, sha256.Sum256([]byte(token)), nil
}

func (s Store) LoginWithInitialPassword(ctx context.Context, username string, password []byte, otp string, allowInitialPassword bool) (Login, error) {
	var login Login
	if !usernamePattern.MatchString(username) || len(password) == 0 || len(password) > MaxPasswordBytes {
		return login, ErrUnauthorized
	}
	var hash string
	err := s.Pool.QueryRow(ctx, `
		SELECT id, username, role_name, password_hash, password_change_required
		FROM luminor.users WHERE username = $1 AND enabled`, username).
		Scan(&login.User.ID, &login.User.Username, &login.User.Role, &hash, &login.PasswordChangeRequired)
	if errors.Is(err, pgx.ErrNoRows) {
		dummy := "$argon2id$v=19$" + passwordFormat + "$" + strings.Repeat("A", 22) + "$" + strings.Repeat("A", 43)
		_ = VerifyPassword(password, dummy)
		return login, ErrUnauthorized
	}
	if err != nil {
		return login, err
	}
	passwordValid := VerifyPassword(password, hash)
	if login.PasswordChangeRequired {
		passwordValid = allowInitialPassword && login.User.Username == "admin" && login.User.Role == "admin" &&
			subtle.ConstantTimeCompare(password, []byte("luminor")) == 1
	}
	if !passwordValid {
		return login, ErrUnauthorized
	}
	token, digest, err := newSessionToken()
	if err != nil {
		return login, err
	}
	if login.PasswordChangeRequired {
		// Older releases derive the plain token digest and cannot authorize a
		// pending credential if the installation rolls back during the first login.
		digest = initialTokenDigest(token)
	}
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
			SELECT $1, id, CURRENT_TIMESTAMP + CASE WHEN password_change_required
				THEN INTERVAL '10 minutes' ELSE INTERVAL '8 hours' END
			FROM luminor.users WHERE id = $2 AND enabled AND password_hash = $3
				AND password_change_required = $4
			RETURNING user_id, expires_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type)
			SELECT user_id, 'auth.login' FROM created
		)
		SELECT expires_at FROM created`, digest[:], login.User.ID, hash, login.PasswordChangeRequired).Scan(&login.ExpiresAt)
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
		  AND s.created_at >= u.password_changed_at
		  AND NOT u.password_change_required`, digest[:], permission).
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
	initialDigest := initialTokenDigest(token)
	var revokedUser int64
	err = s.Pool.QueryRow(ctx, `
		WITH revoked AS (
			UPDATE luminor.sessions s SET revoked_at = GREATEST(s.created_at, clock_timestamp())
			FROM luminor.users u
			WHERE s.user_id = u.id AND s.revoked_at IS NULL AND u.enabled
				AND s.expires_at > clock_timestamp() AND s.created_at >= u.password_changed_at
				AND s.token_hash = CASE WHEN u.password_change_required THEN $2::bytea ELSE $1::bytea END
			RETURNING s.user_id
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type)
			SELECT user_id, 'auth.logout' FROM revoked
		)
		SELECT user_id FROM revoked`, digest[:], initialDigest[:]).Scan(&revokedUser)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrUnauthorized
	}
	return err
}
