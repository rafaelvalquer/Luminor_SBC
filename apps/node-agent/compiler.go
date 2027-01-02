package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

const compilerPath = "/opt/luminor/sbc/lib/opensips/compile-trunks.py"

var simulationTrunkPattern = regexp.MustCompile(`^[a-z][a-z0-9_-]{0,31}$`)
var simulationNumberPattern = regexp.MustCompile(`^[+(0-9][-.()0-9]*$`)
var simulationCallIDPattern = regexp.MustCompile(`^[!-~]{1,255}$`)

func compileProfile(w http.ResponseWriter, r *http.Request) {
	compile(w, r, "compile")
}

func validateProfile(w http.ResponseWriter, r *http.Request) {
	compile(w, r, "validate")
}

func simulateProfile(w http.ResponseWriter, r *http.Request) {
	compile(w, r, "simulate")
}

func simulateProfileV2(w http.ResponseWriter, r *http.Request) {
	compile(w, r, "simulate-v2")
}

func simulateHeaders(w http.ResponseWriter, r *http.Request) {
	compile(w, r, "simulate-headers")
}

func compile(w http.ResponseWriter, r *http.Request, operation string) {
	trunk, number := r.URL.Query().Get("inbound"), r.URL.Query().Get("number")
	at := r.URL.Query().Get("at")
	callID := r.URL.Query().Get("call_id")
	headerPreview := operation == "simulate-headers"
	routingV2 := operation == "simulate-v2"
	numberA, numberB := r.URL.Query().Get("number_a"), r.URL.Query().Get("number_b")
	simulation := operation == "simulate" || routingV2 || headerPreview
	validNumber := validSimulationNumber(number)
	if headerPreview && (!simulationTrunkPattern.MatchString(trunk) ||
		(number != "" && !validNumber) || numberB != "" ||
		(numberA != "" && (number == "" || !validSimulationNumber(numberA))) ||
		(callID != "" && (number == "" || !simulationCallIDPattern.MatchString(callID)))) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid simulation input"})
		return
	}
	if operation == "simulate" && (!simulationTrunkPattern.MatchString(trunk) || !validNumber ||
		(callID != "" && !simulationCallIDPattern.MatchString(callID))) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid simulation input"})
		return
	}
	if routingV2 && (!simulationTrunkPattern.MatchString(trunk) || number != "" ||
		!validSimulationNumber(numberA) || !validSimulationNumber(numberB) ||
		(callID != "" && !simulationCallIDPattern.MatchString(callID))) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid V2 simulation input"})
		return
	}
	var profile []byte
	var preview configuration.HeaderSimulationInput
	if headerPreview {
		decoder := json.NewDecoder(http.MaxBytesReader(w, r.Body, configuration.MaxSIPPreviewJSON))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&preview); err != nil || decoder.Decode(&struct{}{}) != io.EOF ||
			len(preview.Message) == 0 || len(preview.Message) > configuration.MaxSIPPreviewBytes ||
			len(preview.Profile) == 0 || len(preview.Profile) > configuration.MaxProfileBytes {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid header simulation input"})
			return
		}
		profile = preview.Profile
	} else {
		var err error
		profile, err = io.ReadAll(http.MaxBytesReader(w, r.Body, configuration.MaxProfileBytes))
		if err != nil {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid profile body"})
			return
		}
	}
	timeout := 4 * time.Second
	if operation == "validate" {
		timeout = configuration.OpenSIPSValidationTimeout
	}
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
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
	ngIdentity, err := configuration.NGIdentityRequired()
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "B2B NG identity compiler contract unavailable"})
		return
	}
	registrant, err := configuration.RegistrantEnabled()
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP registrant compiler contract unavailable"})
		return
	}
	g722V5, err := configuration.FixedG722V5Enabled()
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "negotiated G.722 compiler contract unavailable"})
		return
	}
	standardAffinity, err := configuration.W2StandardAffinityEnabled(ngIdentity, g722V5)
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "Standard/W2 compiler contract unavailable"})
		return
	}
	mediaMode := "--rc2-draft"
	if standardAffinity {
		mediaMode = "--w2-standard-affinity"
	}
	flags := []string{mediaMode}
	var installedRTPInterfaces []string
	if usesRTPInterface(profile) {
		if !standardAffinity {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "named RTP interfaces require Standard/W2"})
			return
		}
		started := time.Now()
		installedRTPInterfaces, err = readProvisionedRTPInterfaces(ctx)
		if err != nil {
			logValidationCommandUnavailable(ctx, "read_rtp_interface_pair", started)
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "RTP interface pair unavailable"})
			return
		}
		if len(installedRTPInterfaces) == 0 {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "no named RTP interface is provisioned"})
			return
		}
		for _, name := range installedRTPInterfaces {
			flags = append(flags, "--rtp-interface", name)
		}
	}
	switch os.Getenv("LUMINOR_SIP_INVENTORY") {
	case "", "0":
	case "1":
		flags = append(flags, "--sip-inventory")
	default:
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP inventory compiler contract unavailable"})
		return
	}
	if registrant {
		flags = append(flags, "--register-unix", "--registrant-bindings", "/etc/luminor/sbc/registrant-bindings.json")
	}
	if ngIdentity {
		flags = append(flags, "--ng-context-identity")
	}
	if os.Getenv("LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL") != "" {
		flags = append(flags, "--media-observations")
	}
	if g722V5 {
		flags = append(flags, "--negotiated-v5")
	} else {
		opusV3, err := configuration.FixedOpusV3Enabled()
		if err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "negotiated Opus compiler contract unavailable"})
			return
		}
		if opusV3 {
			flags = append(flags, "--negotiated-v3")
		}
	}
	compileArgs := append([]string{"-I", compilerPath, input, "--out", output}, flags...)
	command := exec.CommandContext(ctx, "/usr/bin/python3", compileArgs...)
	var diagnostics compilerDiagnosticsBuffer
	if operation == "compile" {
		command.Env = append(command.Environ(), "LUMINOR_COMPILER_DIAGNOSTICS=1")
		command.Stdout = &diagnostics
	}
	if simulation {
		file, err := os.OpenFile(output, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation workspace unavailable"})
			return
		}
		defer file.Close()
		args := []string{"-I", compilerPath, input, "--simulate", trunk, number}
		if routingV2 {
			args = []string{"-I", compilerPath, input, "--simulate-v2", trunk, numberA, numberB}
		}
		if headerPreview {
			messagePath := filepath.Join(directory, "message.sip")
			if err := os.WriteFile(messagePath, []byte(preview.Message), 0600); err != nil {
				writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation workspace unavailable"})
				return
			}
			args = []string{"-I", compilerPath, input, "--simulate-headers", trunk, messagePath}
			if number != "" {
				args = []string{"-I", compilerPath, input, "--simulate-response-headers", trunk, number, messagePath}
			}
			if numberA != "" {
				args = append(args, "--caller-number="+numberA)
			}
		}
		if at != "" {
			const layout = "2006-01-02T15:04:05Z"
			instant, parseErr := time.Parse(layout, at)
			if parseErr != nil || instant.Format(layout) != at {
				writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid simulation time"})
				return
			}
			args = append(args, "--at", at)
		}
		if callID != "" {
			args = append(args, "--call-id="+callID)
		}
		args = append(args, flags...)
		command = exec.CommandContext(ctx, "/usr/bin/python3", args...)
		command.Stdout = file
	}
	status, limit := http.StatusOK, configuration.MaxArtifactBytes
	if headerPreview {
		limit = configuration.MaxSIPPreviewJSON
	}
	started := time.Now()
	if err := command.Run(); err != nil {
		var exit *exec.ExitError
		rejected := ctx.Err() == nil && errors.As(err, &exit) && exit.ExitCode() == 1
		if rejected && headerPreview {
			status = http.StatusUnprocessableEntity
		} else if rejected {
			writeJSON(w, http.StatusUnprocessableEntity, configuration.CompilerRejection{
				Error:       configuration.CompilerRejectedMessage,
				Diagnostics: configuration.ReadCompilerDiagnostics(&diagnostics.buffer),
			})
			return
		} else {
			if operation == "validate" {
				logValidationCommandUnavailable(ctx, "compile_profile", started)
			}
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "compiler unavailable"})
			return
		}
	}
	file, err := os.Open(output)
	if err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated configuration unavailable"})
		return
	}
	defer file.Close()
	artifact, err := io.ReadAll(io.LimitReader(file, int64(limit)+1))
	if err != nil || len(artifact) == 0 || len(artifact) > limit {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated configuration unavailable"})
		return
	}
	if !simulation {
		if !checkRTPInterfacesArtifact(artifact, installedRTPInterfaces) {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated RTP interface contract differs"})
			return
		}
		if err := configuration.CheckNGIdentityArtifact(string(artifact), ngIdentity); err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated B2B NG identity contract differs"})
			return
		}
		if err := configuration.CheckRegistrantArtifact(string(artifact), registrant); err != nil {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "generated SIP registrant contract differs"})
			return
		}
	}
	if operation == "validate" {
		sum := sha256.Sum256(artifact)
		if hex.EncodeToString(sum[:]) != r.Header.Get("X-Luminor-Artifact-SHA256") {
			writeJSON(w, http.StatusConflict, map[string]string{"error": "compiled artifact differs from draft"})
			return
		}
		validateOpenSIPS(ctx, w, directory, artifact)
		return
	}
	if simulation {
		if !json.Valid(artifact) {
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "simulation result unavailable"})
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(status)
		_, _ = w.Write(artifact)
		return
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(artifact)
}

func validSimulationNumber(number string) bool {
	return len(number) <= configuration.MaxRoutingNumberBytes && simulationNumberPattern.MatchString(number)
}

// Retain at most one byte beyond the limit so truncated output cannot pass validation.
type compilerDiagnosticsBuffer struct{ buffer bytes.Buffer }

func (buffer *compilerDiagnosticsBuffer) Write(data []byte) (int, error) {
	capacity := configuration.MaxCompilerDiagnosticsBytes + 1 - buffer.buffer.Len()
	_, _ = buffer.buffer.Write(data[:min(len(data), capacity)])
	return len(data), nil
}

func validateOpenSIPS(ctx context.Context, w http.ResponseWriter, directory string, artifact []byte) {
	config := filepath.Join(directory, "opensips-validation.cfg")
	if err := os.WriteFile(config, artifact, 0600); err != nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "validation workspace unavailable"})
		return
	}
	command := exec.CommandContext(ctx, "/usr/lib/luminor/sbc/opensips-runtime.sh", "--check", config)
	started := time.Now()
	if err := command.Run(); err != nil {
		var exit *exec.ExitError
		if ctx.Err() == nil && errors.As(err, &exit) && exit.ExitCode() > 0 && exit.ExitCode() != 69 {
			writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": "OpenSIPS rejected the configuration"})
		} else {
			logValidationCommandUnavailable(ctx, "check_opensips", started)
			writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "OpenSIPS validation unavailable"})
		}
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"result": "approved"})
}

func logValidationCommandUnavailable(ctx context.Context, stage string, started time.Time) {
	reason := "subprocess_unavailable"
	switch ctx.Err() {
	case context.DeadlineExceeded:
		reason = "deadline_exceeded"
	case context.Canceled:
		reason = "request_canceled"
	}
	slog.WarnContext(ctx, "configuration validation unavailable",
		"stage", stage, "reason", reason, "elapsed_ms", time.Since(started).Milliseconds())
}
