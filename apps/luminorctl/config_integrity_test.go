package main

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestAssessActiveOpenSIPSConfig(t *testing.T) {
	const (
		applied  = `{"active":{"id":8,"revision_id":41,"status":"applied"},"latest":{"id":8,"revision_id":41,"status":"applied"}}`
		pending  = `{"active":{"id":8,"revision_id":41,"status":"applied"},"latest":{"id":9,"revision_id":42,"status":"pending"}}`
		applying = `{"active":{"id":8,"revision_id":41,"status":"applied"},"latest":{"id":9,"revision_id":42,"status":"applying"}}`
		matches  = `[{"id":41,"opensips_sha256":"ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}]`
		versions = "versions?before=42"
	)
	path := filepath.Join(t.TempDir(), "opensips.cfg")
	if err := os.WriteFile(path, []byte("abc"), 0600); err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		name, first, revision, last, want string
		paths                             []string
	}{
		{"matching", applied, matches, applied, "PASS", []string{"deployments", versions, "deployments"}},
		{"different bytes", applied, `[{"id":41,"opensips_sha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"}]`, applied, "FAIL", []string{"deployments", versions, "deployments"}},
		{"publication started", pending, matches, applying, "UNKNOWN", []string{"deployments", versions, "deployments"}},
		{"publication in progress", applying, "", "", "UNKNOWN", []string{"deployments"}},
		{"no applied revision", `{"active":null,"latest":null}`, "", "", "SKIPPED", []string{"deployments"}},
		{"read denied", "", "", "", "UNKNOWN", []string{"deployments"}},
		{"absent latest field", `{"active":null}`, "", "", "UNKNOWN", []string{"deployments"}},
		{"wrong revision", applied, `[{"id":40,"opensips_sha256":"ignored"}]`, "", "UNKNOWN", []string{"deployments", versions}},
		{"unconfirmed state", applied, matches, "", "UNKNOWN", []string{"deployments", versions, "deployments"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			var paths []string
			responses := []string{tc.first, tc.revision, tc.last}
			var trusted []byte
			state, _, _ := assessActiveConfig(path, func(artifact []byte) { trusted = artifact }, func(path string, into any) error {
				index := len(paths)
				paths = append(paths, path)
				if index >= len(responses) || responses[index] == "" {
					return errors.New("unavailable")
				}
				return json.Unmarshal([]byte(responses[index]), into)
			})
			if (state == "PASS") != (string(trusted) == "abc") {
				t.Fatalf("diagnosis=%s, verified artifact=%t", state, len(trusted) != 0)
			}
			if state != tc.want || !slices.Equal(paths, tc.paths) {
				t.Fatalf("diagnosis=%s, requests=%v", state, paths)
			}
		})
	}
}

func TestReadActiveConfigRejectsUnsafeFiles(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "opensips.cfg")
	if err := os.WriteFile(path, make([]byte, configuration.MaxArtifactBytes+4097), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := readActiveConfig(path); err == nil {
		t.Fatal("oversized artifact accepted")
	}
	if err := os.WriteFile(path, []byte("conf"), 0600); err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(dir, "link.cfg")
	if err := os.Symlink(path, link); err != nil {
		t.Skipf("symlinks unavailable: %v", err)
	}
	if _, err := readActiveConfig(link); err == nil {
		t.Fatal("symbolic link accepted")
	}
}
