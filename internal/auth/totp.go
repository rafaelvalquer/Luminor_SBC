package auth

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha1"
	"crypto/subtle"
	"encoding/base32"
	"encoding/binary"
	"errors"
	"fmt"
	"net/url"
	"strconv"
	"time"

	"github.com/jackc/pgx/v5"
)

var ErrMFAEnabled = errors.New("TOTP is already enabled")

type TOTP struct {
	cipher cipher.AEAD
}

func NewTOTP(key []byte) (*TOTP, error) {
	if len(key) != 32 {
		return nil, errors.New("TOTP encryption requires a 32-byte key")
	}
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	box, err := cipher.NewGCM(block)
	if err != nil {
		return nil, err
	}
	return &TOTP{cipher: box}, nil
}

func (t *TOTP) seal(userID int64, secret []byte) ([]byte, error) {
	nonce := make([]byte, t.cipher.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	return t.cipher.Seal(nonce, nonce, secret, []byte(strconv.FormatInt(userID, 10))), nil
}

func (t *TOTP) verify(userID int64, sealed []byte, code string, lastStep int64, now time.Time) (int64, error) {
	if len(code) != 6 {
		return 0, ErrUnauthorized
	}
	if len(sealed) != t.cipher.NonceSize()+t.cipher.Overhead()+20 {
		return 0, errors.New("invalid sealed TOTP secret")
	}
	nonceSize := t.cipher.NonceSize()
	secret, err := t.cipher.Open(nil, sealed[:nonceSize], sealed[nonceSize:], []byte(strconv.FormatInt(userID, 10)))
	if err != nil {
		return 0, err
	}
	defer clear(secret)
	current := now.Unix() / 30
	found := int64(-1)
	for _, step := range []int64{current - 1, current, current + 1} {
		if step > lastStep && subtle.ConstantTimeCompare([]byte(code), []byte(totpCode(secret, step))) == 1 {
			found = step
		}
	}
	if found < 0 {
		return 0, ErrUnauthorized
	}
	return found, nil
}

func totpCode(secret []byte, step int64) string {
	var counter [8]byte
	binary.BigEndian.PutUint64(counter[:], uint64(step))
	mac := hmac.New(sha1.New, secret)
	_, _ = mac.Write(counter[:])
	digest := mac.Sum(nil)
	offset := digest[len(digest)-1] & 0xf
	value := binary.BigEndian.Uint32(digest[offset:offset+4]) & 0x7fffffff
	return fmt.Sprintf("%06d", value%1_000_000)
}

func lockIdentity(ctx context.Context, tx pgx.Tx, userID int64) error {
	_, err := tx.Exec(ctx, "SELECT pg_advisory_xact_lock(-($1::bigint))", userID)
	return err
}

func (s Store) BeginTOTP(ctx context.Context, user Principal, password []byte) (string, error) {
	var hash string
	err := s.Pool.QueryRow(ctx, `
		SELECT password_hash FROM luminor.users WHERE id = $1 AND enabled`, user.ID).Scan(&hash)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", ErrUnauthorized
	}
	if err != nil {
		return "", err
	}
	if !VerifyPassword(password, hash) {
		return "", ErrUnauthorized
	}
	var secret [20]byte
	if _, err := rand.Read(secret[:]); err != nil {
		return "", err
	}
	defer clear(secret[:])
	sealed, err := s.TOTP.seal(user.ID, secret[:])
	if err != nil {
		return "", err
	}
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(context.Background())
	if err := lockIdentity(ctx, tx, user.ID); err != nil {
		return "", err
	}
	result, err := tx.Exec(ctx, `
		INSERT INTO luminor.user_totp (user_id, sealed_secret, setup_expires_at)
		SELECT id, $2, CURRENT_TIMESTAMP + INTERVAL '10 minutes'
		FROM luminor.users WHERE id = $1 AND enabled AND password_hash = $3
		ON CONFLICT (user_id) DO UPDATE SET sealed_secret = EXCLUDED.sealed_secret,
			setup_expires_at = EXCLUDED.setup_expires_at, failed_attempts = 0
		WHERE luminor.user_totp.enabled_at IS NULL`, user.ID, sealed, hash)
	if err != nil {
		return "", err
	}
	if result.RowsAffected() != 1 {
		return "", ErrMFAEnabled
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	parameters := url.Values{
		"secret": {base32.StdEncoding.WithPadding(base32.NoPadding).EncodeToString(secret[:])},
		"issuer": {"Luminor SBC"}, "algorithm": {"SHA1"}, "digits": {"6"}, "period": {"30"},
	}
	return (&url.URL{
		Scheme: "otpauth", Host: "totp", Path: "/Luminor SBC:" + user.Username,
		RawQuery: parameters.Encode(),
	}).String(), nil
}

func (s Store) ConfirmTOTP(ctx context.Context, user Principal, code string) error {
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(context.Background())
	if err := lockIdentity(ctx, tx, user.ID); err != nil {
		return err
	}
	var sealed []byte
	err = tx.QueryRow(ctx, `
		SELECT sealed_secret FROM luminor.user_totp
		WHERE user_id = $1 AND enabled_at IS NULL AND setup_expires_at > CURRENT_TIMESTAMP AND failed_attempts < 5
		  AND EXISTS (SELECT 1 FROM luminor.users WHERE id = $1 AND enabled)`, user.ID).Scan(&sealed)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrUnauthorized
	}
	if err != nil {
		return err
	}
	step, err := s.TOTP.verify(user.ID, sealed, code, -1, time.Now())
	if errors.Is(err, ErrUnauthorized) {
		if _, updateErr := tx.Exec(ctx, `
			UPDATE luminor.user_totp SET failed_attempts = failed_attempts + 1 WHERE user_id = $1`,
			user.ID); updateErr != nil {
			return updateErr
		}
		if commitErr := tx.Commit(ctx); commitErr != nil {
			return commitErr
		}
		return err
	}
	if err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE luminor.user_totp SET enabled_at = clock_timestamp(), last_step = $2 WHERE user_id = $1`,
		user.ID, step); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE luminor.sessions SET revoked_at = clock_timestamp()
		WHERE user_id = $1 AND revoked_at IS NULL`, user.ID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO luminor.audit_events (actor_id, event_type, target_user_id)
		VALUES ($1, 'auth.totp.enable', $1)`, user.ID); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
