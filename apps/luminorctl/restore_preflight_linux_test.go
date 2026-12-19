package main

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const testRecoveryRevision = "0123456789abcdef0123456789abcdef01234567"
const testRecoverySecret = "test-only-sensitive-content"

func recoveryFixture(t *testing.T, revision string) (string, string) {
	t.Helper()
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	var manifest strings.Builder
	for _, name := range []string{
		"backup.dump", "opensips.cfg", "rtpengine.conf", "profile.json",
		"revision.txt", "counts.txt", "totp-key", "initial-admin-password",
	} {
		payload := name + ":" + testRecoverySecret
		if name == "revision.txt" {
			payload = revision
		}
		writeReleaseFixture(t, directory, name, []byte(payload))
		fmt.Fprintf(&manifest, "%x  %s\n", sha256.Sum256([]byte(payload)), name)
	}
	writeReleaseFixture(t, directory, "SHA256SUMS", []byte(manifest.String()))
	return directory, fmt.Sprintf("%x", sha256.Sum256([]byte(manifest.String())))
}

func TestRestorePreflight(t *testing.T) {
	const different = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	for _, tc := range []struct {
		name     string
		revision string
		target   string
		change   func(t *testing.T, root string) string
		status   string
		code     int
		verified int
	}{
		{"matches", testRecoveryRevision + "\n", testRecoveryRevision, nil, "verified", 0, 9},
		{"mismatch", testRecoveryRevision + "\n", different, nil, "revision_mismatch", 1, 9},
		{"malformed revision", testRecoverySecret + "\n", testRecoveryRevision, nil, "failed", 1, 0},
		{"multiple lines", testRecoveryRevision + "\n\n", testRecoveryRevision, nil, "failed", 1, 0},
		{"invalid target", testRecoveryRevision + "\n", testRecoverySecret, nil, "", 2, 0},
		{"tampered secret", testRecoveryRevision + "\n", testRecoveryRevision, func(t *testing.T, root string) string {
			writeReleaseFixture(t, root, "totp-key", []byte(testRecoverySecret))
			return ""
		}, "failed", 1, 0},
		{"untrusted manifest before payload", testRecoveryRevision + "\n", testRecoveryRevision, func(t *testing.T, root string) string {
			if err := os.Remove(filepath.Join(root, "backup.dump")); err != nil {
				t.Fatal(err)
			}
			return strings.Repeat("0", 64)
		}, "failed", 1, 0},
		{"public directory", testRecoveryRevision + "\n", testRecoveryRevision, func(t *testing.T, root string) string {
			if err := os.Chmod(root, 0750); err != nil {
				t.Fatal(err)
			}
			return ""
		}, "failed", 1, 0},
		{"symlink", testRecoveryRevision + "\n", testRecoveryRevision, func(t *testing.T, root string) string {
			asset := filepath.Join(root, "totp-key")
			fixed := filepath.Join(t.TempDir(), "matching")
			if err := os.Rename(asset, fixed); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(fixed, asset); err != nil {
				t.Fatal(err)
			}
			return ""
		}, "failed", 1, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			directory, digest := recoveryFixture(t, tc.revision)
			if tc.change != nil {
				if replacement := tc.change(t, directory); replacement != "" {
					digest = replacement
				}
			}
			individualDigest := fmt.Sprintf("%x", sha256.Sum256([]byte("totp-key:"+testRecoverySecret)))
			for _, format := range []string{"text", "json"} {
				args := []string{"restore", "--check", "--backup-dir", directory,
					"--manifest-sha256", digest, "--target-revision", tc.target}
				if format == "json" {
					args = append([]string{"--json"}, args...)
				}
				var out, errOut bytes.Buffer
				code := run(args, &out, &errOut)
				transcript := out.String() + errOut.String()
				if code != tc.code || strings.Contains(transcript, testRecoverySecret) ||
					strings.Contains(transcript, individualDigest) || strings.Contains(transcript, directory) {
					t.Fatalf("%s: código %d, saída %q", format, code, transcript)
				}
				if tc.name == "untrusted manifest before payload" && !strings.Contains(errOut.String(), "SHA-256 divergente em SHA256SUMS") {
					t.Fatalf("erro inesperado: %s", errOut.String())
				}
				if format == "json" && tc.status != "" {
					var report restoreCheck
					if err := json.Unmarshal(out.Bytes(), &report); err != nil ||
						report.Status != tc.status || report.Verified != tc.verified ||
						report.Executor != "unavailable" || len(report.Impact) != 3 {
						t.Fatalf("resposta inesperada: %s (%v)", out.String(), err)
					}
				}
			}
		})
	}
}
