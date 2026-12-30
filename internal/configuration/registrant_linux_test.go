package configuration

import (
	"os"
	"path/filepath"
	"testing"
)

func TestRegistrantEnabled(t *testing.T) {
	path := filepath.Join(t.TempDir(), "registrant.enabled")
	if enabled, err := registrantEnabled(path); err != nil || enabled {
		t.Fatalf("missing marker enabled=%t err=%v", enabled, err)
	}
	if err := os.Symlink(path+".missing", path); err != nil {
		t.Fatal(err)
	}
	if enabled, err := registrantEnabled(path); err == nil || enabled {
		t.Fatalf("dangling symlink enabled=%t err=%v", enabled, err)
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(registrantSelectionContent), 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if os.Geteuid() != 0 || os.Getegid() != 0 {
		if enabled, err := registrantEnabled(path); err == nil || enabled {
			t.Fatalf("unprivileged marker enabled=%t err=%v", enabled, err)
		}
		return
	}
	if enabled, err := registrantEnabled(path); err != nil || !enabled {
		t.Fatalf("valid marker enabled=%t err=%v", enabled, err)
	}
	if err := os.Chmod(path, 0664); err != nil {
		t.Fatal(err)
	}
	if enabled, err := registrantEnabled(path); err == nil || enabled {
		t.Fatalf("writable marker enabled=%t err=%v", enabled, err)
	}
	if err := os.Chmod(path, 0644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(registrantSelectionContent+"\n"), 0644); err != nil {
		t.Fatal(err)
	}
	if enabled, err := registrantEnabled(path); err == nil || enabled {
		t.Fatalf("malformed marker enabled=%t err=%v", enabled, err)
	}
}
