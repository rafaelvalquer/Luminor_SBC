//go:build linux

package configuration

import (
	"os"
	"path/filepath"
	"testing"
)

func TestFixedCodecEnabled(t *testing.T) {
	dir := t.TempDir()
	valid, invalid, link := filepath.Join(dir, "valid"), filepath.Join(dir, "invalid"), filepath.Join(dir, "link")
	for _, file := range []struct {
		path string
		mode os.FileMode
	}{{valid, 0644}, {invalid, 0660}} {
		if err := os.WriteFile(file.path, nil, file.mode); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(file.path, file.mode); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.Symlink(valid, link); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		name, selection, manifest string
		enabled, failed           bool
	}{
		{"W2 disabled", "0", valid, false, false},
		{"older pair", "1", filepath.Join(dir, "missing"), false, false},
		{"installed G.722 pair", "1", valid, true, false},
		{"invalid permissions", "1", invalid, false, true},
		{"symbolic link", "1", link, false, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			t.Setenv("LUMINOR_RTCP_W2_DEFERRED", test.selection)
			enabled, err := fixedCodecEnabled(test.manifest, "G.722")
			if enabled != test.enabled || (err != nil) != test.failed {
				t.Fatalf("capability = %t, %v; want enabled %t and error %t", enabled, err, test.enabled, test.failed)
			}
		})
	}
}
