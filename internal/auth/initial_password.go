package auth

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

func (s Store) ChangeInitialPassword(ctx context.Context, token string, password []byte) (Login, error) {
	var login Login
	if _, err := tokenDigest(token); err != nil {
		return login, err
	}
	digest := initialTokenDigest(token)
	if len(password) < minPasswordBytes || len(password) > MaxPasswordBytes {
		return login, ErrInvalidPassword
	}

	err := s.Pool.QueryRow(ctx, `
		SELECT u.id FROM luminor.sessions s JOIN luminor.users u ON u.id = s.user_id
		WHERE s.token_hash = $1 AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
			AND u.enabled AND u.password_change_required AND s.created_at >= u.password_changed_at`,
		digest[:]).Scan(&login.User.ID)
	if errors.Is(err, pgx.ErrNoRows) {
		return Login{}, ErrUnauthorized
	}
	if err != nil {
		return Login{}, err
	}
	hash, err := HashPassword(password)
	if err != nil {
		return Login{}, err
	}
	newToken, newDigest, err := newSessionToken()
	if err != nil {
		return Login{}, err
	}
	err = s.Pool.QueryRow(ctx, `
		SELECT username, role_name, expires_at FROM luminor.complete_initial_password($1, $2, $3)`,
		digest[:], hash, newDigest[:]).Scan(&login.User.Username, &login.User.Role, &login.ExpiresAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return Login{}, ErrUnauthorized
	}
	if err != nil {
		return Login{}, err
	}
	login.Token = newToken
	return login, nil
}
