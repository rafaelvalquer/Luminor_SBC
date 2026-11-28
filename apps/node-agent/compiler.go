package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const compilerPath = "/opt/luminor/sbc/lib/opensips/compile-trunks.py"

var moduleDirectoryPattern = regexp.MustCompile(`^/[A-Za-z0-9_/.-]+$`)

func compileProfile(w http.ResponseWriter, r *http.Request) {
	compile(w, r, false)
}

func validateProfile(w http.ResponseWriter, r *http.Request) {
	compile(w, r, true)
}

func compile(w http.ResponseWriter, r *http.Request, validate bool) {
	profile, err := io.ReadAll(http.MaxBytesReader(w, r.Body, configuration.MaxProfileBytes))
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid profile body"})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
	defer cancel()
	directory, err := os.MkdirTemp("", "luminor-config-")
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler workspace unavailable"})
		return
	}
	defer os.RemoveAll(directory)
	input := filepath.Join(directory, "profile.json")
	output := filepath.Join(directory, "opensips.cfg")
	if err := os.WriteFile(input, profile, 0600); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler workspace unavailable"})
		return
	}
	if _, err := os.Stat(compilerPath); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler unavailable"})
		return
	}
	command := exec.CommandContext(ctx, "/usr/bin/python3", "-I", compilerPath, input, "--out", output)
	if err := command.Run(); err != nil {
		var exit *exec.ExitError
		if ctx.Err() == nil && errors.As(err, &exit) && exit.ExitCode() == 1 {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "profile rejected by compiler"})
		} else {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler unavailable"})
		}
		return
	}
	file, err := os.Open(output)
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated configuration unavailable"})
		return
	}
	defer file.Close()
	artifact, err := io.ReadAll(io.LimitReader(file, configuration.MaxArtifactBytes+1))
	if err != nil || len(artifact) == 0 || len(artifact) > configuration.MaxArtifactBytes {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated configuration unavailable"})
		return
	}
	if validate {
		sum := sha256.Sum256(artifact)
		if hex.EncodeToString(sum[:]) != r.Header.Get("X-Luminor-Artifact-SHA256") {
			writeJSON(w, http.StatusConflict, map[string]string{"error": "compiled artifact differs from draft"})
			return
		}
		validateOpenSIPS(ctx, w, directory, artifact)
		return
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(artifact)
}

func validateOpenSIPS(ctx context.Context, w http.ResponseWriter, directory string, artifact []byte) {
	moduleDirectory := os.Getenv("LUMINOR_OPENSIPS_MODULE_DIR")
	if !moduleDirectoryPattern.MatchString(moduleDirectory) {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "OpenSIPS module directory unavailable"})
		return
	}
	if _, err := os.Stat(filepath.Join(moduleDirectory, "b2b_logic.so")); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "OpenSIPS modules unavailable"})
		return
	}
	config := filepath.Join(directory, "opensips-validation.cfg")
	runtime := append([]byte("mpath=\""+filepath.Clean(moduleDirectory)+"/\"\n"), artifact...)
	if err := os.WriteFile(config, runtime, 0600); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "validation workspace unavailable"})
		return
	}
	command := exec.CommandContext(ctx, "/usr/sbin/opensips", "-C", "-f", config)
	if err := command.Run(); err != nil {
		var exit *exec.ExitError
		if ctx.Err() == nil && errors.As(err, &exit) && exit.ExitCode() > 0 {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "OpenSIPS rejected the configuration"})
		} else {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "OpenSIPS validation unavailable"})
		}
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"result": "approved"})
}
