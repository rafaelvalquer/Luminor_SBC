package main

import (
	"context"
	"errors"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const compilerPath = "/opt/luminor/sbc/lib/opensips/compile-trunks.py"

func compileProfile(w http.ResponseWriter, r *http.Request) {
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
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(artifact)
}
