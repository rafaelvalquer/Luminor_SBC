// Package auth implements credentials for the Luminor management plane.
package auth

import (
	"crypto/rand"
	"encoding/base64"
	"errors"
	"fmt"

	"golang.org/x/crypto/argon2"
)

const minPasswordBytes = 15
const MaxPasswordBytes = 256

// HashPassword creates a salted Argon2id verifier in PHC format.
func HashPassword(password []byte) (string, error) {
	if len(password) < minPasswordBytes || len(password) > MaxPasswordBytes {
		return "", errors.New("password must be between 15 and 256 bytes")
	}
	const memoryKiB = 64 * 1024
	const iterations = 3
	const parallelism = 1
	var salt [16]byte
	if _, err := rand.Read(salt[:]); err != nil {
		return "", err
	}
	digest := argon2.IDKey(password, salt[:], iterations, memoryKiB, parallelism, 32)
	raw := base64.RawStdEncoding
	return fmt.Sprintf("$argon2id$v=%d$m=%d,t=%d,p=%d$%s$%s", argon2.Version,
		memoryKiB, iterations, parallelism, raw.EncodeToString(salt[:]), raw.EncodeToString(digest)), nil
}
