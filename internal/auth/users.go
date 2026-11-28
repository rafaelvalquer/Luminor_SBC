package auth

import (
	"bytes"
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

var ErrInvalidUser = errors.New("invalid user details")
var ErrUserExists = errors.New("username already exists")

type User struct {
	ID        int64     `json:"id"`
	Username  string    `json:"username"`
	Role      string    `json:"role"`
	Enabled   bool      `json:"enabled"`
	CreatedAt time.Time `json:"created_at"`
}

type UserPage struct {
	Users     []User `json:"users"`
	NextAfter *int64 `json:"next_after,omitempty"`
}

type Role struct {
	Name        string   `json:"name"`
	Permissions []string `json:"permissions"`
}

func (s Store) CreateUser(ctx context.Context, actor int64, username, role string, password []byte) (User, error) {
	var user User
	if !usernamePattern.MatchString(username) || bytes.ContainsAny(password, "\r\n\x00") ||
		(role != "admin" && role != "operator" && role != "viewer") {
		return user, ErrInvalidUser
	}
	hash, err := HashPassword(password)
	if err != nil {
		if len(password) < minPasswordBytes || len(password) > MaxPasswordBytes {
			return user, ErrInvalidUser
		}
		return user, err
	}
	err = s.Pool.QueryRow(ctx, `
		WITH created AS (
			INSERT INTO luminor.users (username, password_hash, role_name)
			SELECT $1, $2, $3
			FROM luminor.users actor
			WHERE actor.id = $4 AND actor.enabled AND EXISTS (
				SELECT 1 FROM luminor.role_permissions p
				WHERE p.role_name = actor.role_name AND p.permission = 'users:manage'
			)
			RETURNING id, username, role_name, enabled, created_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, target_user_id)
			SELECT $4, 'user.create', id FROM created
		)
		SELECT id, username, role_name, enabled, created_at FROM created`,
		username, hash, role, actor).Scan(&user.ID, &user.Username, &user.Role, &user.Enabled, &user.CreatedAt)
	var pgError *pgconn.PgError
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		return user, ErrForbidden
	case errors.As(err, &pgError) && pgError.Code == "23505" && pgError.ConstraintName == "users_username_key":
		return user, ErrUserExists
	default:
		return user, err
	}
}

func (s Store) Users(ctx context.Context, after int64, limit int) (UserPage, error) {
	page := UserPage{Users: make([]User, 0, limit)}
	rows, err := s.Pool.Query(ctx, `
		SELECT id, username, role_name, enabled, created_at FROM luminor.users
		WHERE id > $1 ORDER BY id LIMIT $2`, after, limit+1)
	if err != nil {
		return page, err
	}
	defer rows.Close()
	for rows.Next() {
		var user User
		if err := rows.Scan(&user.ID, &user.Username, &user.Role, &user.Enabled, &user.CreatedAt); err != nil {
			return page, err
		}
		if len(page.Users) == limit {
			page.NextAfter = &page.Users[limit-1].ID
			break
		}
		page.Users = append(page.Users, user)
	}
	return page, rows.Err()
}

func (s Store) Roles(ctx context.Context) ([]Role, error) {
	roles := make([]Role, 0)
	rows, err := s.Pool.Query(ctx, `
		SELECT r.name, ARRAY(
			SELECT p.permission FROM luminor.role_permissions p
			WHERE p.role_name = r.name ORDER BY p.permission
		)
		FROM luminor.roles r ORDER BY r.name`)
	if err != nil {
		return roles, err
	}
	defer rows.Close()
	for rows.Next() {
		var role Role
		if err := rows.Scan(&role.Name, &role.Permissions); err != nil {
			return roles, err
		}
		roles = append(roles, role)
	}
	return roles, rows.Err()
}
