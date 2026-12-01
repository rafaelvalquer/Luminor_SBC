package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

func TestWebConsoleKeepsAPIAndAssetsSeparate(t *testing.T) {
	dist := t.TempDir()
	if err := os.Mkdir(filepath.Join(dist, "assets"), 0700); err != nil {
		t.Fatal(err)
	}
	for name, body := range map[string]string{"index.html": "<html>console</html>", "assets/app.js": "export {}"} {
		if err := os.WriteFile(filepath.Join(dist, name), []byte(body), 0600); err != nil {
			t.Fatal(err)
		}
	}
	root, err := openWebConsole(dist)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { root.Close() })
	private := filepath.Join(t.TempDir(), "private.txt")
	if err := os.WriteFile(private, []byte("outside the web root"), 0600); err != nil {
		t.Fatal(err)
	}
	hasSymlink := os.Symlink(private, filepath.Join(dist, "assets", "outside.txt")) == nil
	handler := withWebConsole(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/v1/system/status" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		http.NotFound(w, r)
	}), root)
	for _, trial := range []struct {
		method, path string
		status       int
	}{
		{http.MethodGet, "/", http.StatusOK},
		{http.MethodHead, "/assets/app.js", http.StatusOK},
		{http.MethodGet, "/assets/", http.StatusNotFound},
		{http.MethodGet, "/assets/../index.html", http.StatusNotFound},
		{http.MethodPost, "/", http.StatusMethodNotAllowed},
		{http.MethodGet, "/api/v1/system/status", http.StatusUnauthorized},
		{http.MethodGet, "/api/v1/unknown", http.StatusNotFound},
	} {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(trial.method, trial.path, nil))
		if response.Code != trial.status {
			t.Errorf("%s %s returned %d, want %d", trial.method, trial.path, response.Code, trial.status)
		}
		if trial.status == http.StatusOK && response.Header().Get("Content-Security-Policy") == "" {
			t.Errorf("%s is missing the console's CSP", trial.path)
		}
	}
	if hasSymlink {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/assets/outside.txt", nil))
		if response.Code != http.StatusNotFound {
			t.Errorf("asset escaping the console root returned %d", response.Code)
		}
	}
}
