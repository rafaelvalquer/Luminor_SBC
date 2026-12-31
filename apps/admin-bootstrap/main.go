package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"regexp"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

var usernamePattern = regexp.MustCompile(`^[a-z][a-z0-9_.-]{2,63}$`)

func createAdministrator(ctx context.Context, username, hash string, requirePasswordChange bool) error {
	connection, err := pgx.Connect(ctx, "")
	if err != nil {
		return errors.New("could not connect to PostgreSQL with the configured credentials")
	}
	defer connection.Close(context.Background())
	tx, err := connection.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(context.Background())
	if _, err := tx.Exec(ctx, "LOCK TABLE luminor.users IN SHARE ROW EXCLUSIVE MODE"); err != nil {
		return err
	}
	var initialized bool
	if err := tx.QueryRow(ctx, "SELECT EXISTS (SELECT 1 FROM luminor.users)").Scan(&initialized); err != nil {
		return err
	}
	if initialized {
		return errors.New("bootstrap refused because the user store is already initialized")
	}
	var userID int64
	err = tx.QueryRow(ctx, `
		INSERT INTO luminor.users (username, password_hash, role_name, password_change_required)
		VALUES ($1, $2, 'admin', $3) RETURNING id`, username, hash, requirePasswordChange).Scan(&userID)
	if err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO luminor.audit_events (actor_id, event_type)
		VALUES ($1, 'admin.bootstrap')`, userID); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

func run(username string, requirePasswordChange bool) error {
	if !usernamePattern.MatchString(username) {
		return errors.New("username must be 3–64 characters and use lowercase ASCII letters, digits, dots, underscores or dashes")
	}
	if requirePasswordChange {
		if username != "admin" {
			return errors.New("initial activation requires the admin account")
		}
		// The published initial password is validated only in the activation flow.
		// An older API running after a rollback cannot use it for a full session.
		var placeholder [32]byte
		defer clear(placeholder[:])
		if _, err := rand.Read(placeholder[:]); err != nil {
			return err
		}
		return createWithPassword(username, placeholder[:], true)
	}
	raw, err := io.ReadAll(io.LimitReader(os.Stdin, auth.MaxPasswordBytes+3))
	if err != nil {
		return fmt.Errorf("read password: %w", err)
	}
	defer clear(raw)
	password := bytes.TrimSuffix(bytes.TrimSuffix(raw, []byte("\n")), []byte("\r"))
	if bytes.ContainsAny(password, "\r\n\x00") {
		return errors.New("supply exactly one password line")
	}
	return createWithPassword(username, password, false)
}

func createWithPassword(username string, password []byte, requirePasswordChange bool) error {
	hash, err := auth.HashPassword(password)
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	return createAdministrator(ctx, username, hash, requirePasswordChange)
}

func main() {
	username := flag.String("username", "", "name of the first administrator; password is read from stdin")
	requirePasswordChange := flag.Bool("require-password-change", false, "create admin in initial activation mode without reading stdin")
	flag.Parse()
	if err := run(*username, *requirePasswordChange); err != nil {
		fmt.Fprintln(os.Stderr, "bootstrap failed:", err)
		os.Exit(1)
	}
	fmt.Println("Administrator created")
}
