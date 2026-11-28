// Package auth implements credentials for the Luminor management plane.
package auth

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"strings"

	"golang.org/x/crypto/argon2"
)

const minPasswordBytes = 15
const MaxPasswordBytes = 256
const memoryKiB = 64 * 1024
const iterations = 3
const parallelism = 1
const passwordFormat = "m=65536,t=3,p=1"

// HashPassword creates a salted Argon2id verifier in PHC format.
func HashPassword(password []byte) (string, error) {
	if len(password) < minPasswordBytes || len(password) > MaxPasswordBytes {
		return "", errors.New("password must be between 15 and 256 bytes")
	}
	var salt [16]byte
	if _, err := rand.Read(salt[:]); err != nil {
		return "", err
	}
	digest := argon2.IDKey(password, salt[:], iterations, memoryKiB, parallelism, 32)
	raw := base64.RawStdEncoding
	return fmt.Sprintf("$argon2id$v=%d$%s$%s$%s", argon2.Version, passwordFormat,
		raw.EncodeToString(salt[:]), raw.EncodeToString(digest)), nil
}

// VerifyPassword accepts only the bounded PHC parameters emitted by HashPassword.
func VerifyPassword(password []byte, encoded string) bool {
	parts := strings.Split(encoded, "$")
	if len(password) > MaxPasswordBytes || len(parts) != 6 || parts[0] != "" ||
		parts[1] != "argon2id" || parts[2] != "v=19" || parts[3] != passwordFormat {
		return false
	}
	raw := base64.RawStdEncoding.Strict()
	salt, saltErr := raw.DecodeString(parts[4])
	expected, digestErr := raw.DecodeString(parts[5])
	if saltErr != nil || digestErr != nil || len(salt) != 16 || len(expected) != 32 {
		return false
	}
	actual := argon2.IDKey(password, salt, iterations, memoryKiB, parallelism, 32)
	defer clear(actual)
	return subtle.ConstantTimeCompare(actual, expected) == 1
}
