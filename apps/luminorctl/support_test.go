package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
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
	entries := map[string]any{"services/opensips-events.json": events}
	manifest := bundleManifest{Created: time.Now().UTC(), Version: version, Policy: "luminor-support-allowlist-v2"}
	addBundleObservations(entries, &manifest, []checkResult{
		{ID: "routes-4", Evidence: map[string]int{"routes_observed": 0, "default_routes_observed": 0, "private": 99}},
		{ID: "routes-6", Evidence: map[string]int{"default_routes_observed": 0}},
		{ID: "rtpengine-media-runtime", Evidence: mediaRuntimeEvidence{
			Statistics: &media.Statistics{Sessions: 3},
			Runtime:    &mediaRuntime{ProcessingMode: "userspace", Interfaces: []mediaInterface{{Name: "private-interface"}}},
		}},
	})
	addBundleRevision(t.Context(), entries, &manifest, "")
	data, err := encodeBundle(t.Context(), entries, manifest, maxBundleBytes)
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
		if header.Mode != 0600 || bytes.Contains(data, []byte(secret)) || bytes.Contains(data, []byte("node-private")) || bytes.Contains(data, []byte("private-interface")) {
			t.Fatalf("invalid mode or sensitive data in %s", header.Name)
		}
	}
	for _, name := range []string{"services/opensips-events.json", "network/route-counts.json", "media/aggregates.json", "manifest.json"} {
		if len(contents[name]) == 0 || !strings.Contains(string(contents["checksums.sha256"]), fmt.Sprintf("%x  %s", sha256.Sum256(contents[name]), name)) {
			t.Fatalf("missing checksum for %s", name)
		}
	}
	expected := map[string]string{
		"network/route-counts.json": "{" + `"ipv4":{"routes_observed":0,"default_routes_observed":0}` + "}",
		"media/aggregates.json":     `{"processing_mode":"userspace","statistics":{"sessions":3,"transcoded_media":0,"relayed_packets":0,"relay_errors":0}}`,
	}
	for name, want := range expected {
		var compact bytes.Buffer
		if err := json.Compact(&compact, contents[name]); err != nil || compact.String() != want {
			t.Fatalf("projeção inesperada %s: %s (%v)", name, contents[name], err)
		}
	}
	var stored bundleManifest
	if err := json.Unmarshal(contents["manifest.json"], &stored); err != nil || stored.Version != version ||
		stored.Policy != "luminor-support-allowlist-v2" || len(stored.Collected) != 3 {
		t.Fatalf("manifesto inesperado: %+v (%v)", stored, err)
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
