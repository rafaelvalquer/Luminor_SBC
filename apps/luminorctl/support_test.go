package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestJournalAndBundleProjection(t *testing.T) {
	const secret = "Bearer secret; INVITE sip:55512345; Call-ID private"
	payload := fmt.Sprintf("{\"MESSAGE\":%q,\"_HOSTNAME\":\"node-private\",\"PRIORITY\":\"4\",\"__REALTIME_TIMESTAMP\":\"1760000000000000\"}\n", secret)
	events, err := parseJournal([]byte(payload), 1)
	if err != nil || len(events) != 1 || events[0].Priority != 4 {
		t.Fatalf("journal: %v %v", events, err)
	}
	if _, err := parseJournal([]byte(payload+payload), 1); err == nil {
		t.Fatal("missing journal limit")
	}
	data, err := encodeBundle(t.Context(), map[string]any{"services/opensips-events.json": events}, bundleManifest{Created: time.Now().UTC()}, maxBundleBytes)
	if err != nil {
		t.Fatal(err)
	}
	reader, err := gzip.NewReader(bytes.NewReader(data))
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	archive := tar.NewReader(reader)
	contents := map[string][]byte{}
	for {
		header, err := archive.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		data, err := io.ReadAll(archive)
		if err != nil {
			t.Fatal(err)
		}
		contents[header.Name] = data
		if header.Mode != 0600 || bytes.Contains(data, []byte(secret)) || bytes.Contains(data, []byte("node-private")) {
			t.Fatalf("invalid mode or sensitive data in %s", header.Name)
		}
	}
	for _, name := range []string{"services/opensips-events.json", "manifest.json"} {
		if len(contents[name]) == 0 || !strings.Contains(string(contents["checksums.sha256"]), fmt.Sprintf("%x  %s", sha256.Sum256(contents[name]), name)) {
			t.Fatalf("missing checksum for %s", name)
		}
	}
	if _, err := encodeBundle(t.Context(), map[string]any{"huge.json": strings.Repeat("x", maxBundleBytes)}, bundleManifest{}, maxBundleBytes); err == nil {
		t.Fatal("missing bundle limit")
	}
}

func TestBundleStorage(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("Linux permissions")
	}
	dir := t.TempDir()
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(dir, link); err != nil {
		t.Fatal(err)
	}
	if _, err := saveBundle(t.Context(), link, []byte("data")); err == nil {
		t.Fatal("accepted a symlink destination")
	}
	if _, err := saveBundle(t.Context(), filepath.Join(dir, "missing"), nil); err == nil {
		t.Fatal("accepted missing directory")
	}
	ctx, cancel := context.WithCancel(t.Context())
	cancel()
	if _, err := saveBundle(ctx, dir, []byte("data")); err == nil {
		t.Fatal("ignored cancellation")
	}
	if entries, err := os.ReadDir(dir); err != nil || len(entries) != 0 {
		t.Fatalf("partial output: %v %v", entries, err)
	}
	var group sync.WaitGroup
	for range 4 {
		group.Go(func() {
			path, err := saveBundle(t.Context(), dir, []byte("data"))
			if err != nil {
				t.Error(err)
				return
			}
			for index, name := range []string{path, filepath.Dir(path)} {
				mode := []os.FileMode{0600, 0700}[index]
				stat, err := os.Stat(name)
				if err != nil || stat.Mode().Perm() != mode {
					t.Errorf("wrong permissions: %v %v", stat, err)
				}
			}
		})
	}
	group.Wait()
	if entries, err := os.ReadDir(dir); err != nil || len(entries) != 4 {
		t.Fatalf("concurrent output: %v %v", entries, err)
	}
}
