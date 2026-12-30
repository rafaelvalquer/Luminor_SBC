package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

func TestV2SimulationRejectsInvalidInputBeforeCompiler(t *testing.T) {
	for _, query := range []string{
		"inbound=pbx&number_a=5500",
		"inbound=pbx&number_a=5500&number_b=7%40host",
		"inbound=pbx&number_a=5500&number_b=7000&number=7000",
		"inbound=not%20a%20trunk&number_a=5500&number_b=7000",
		"inbound=pbx&number_a=5500&number_b=7000&call_id=invalid%20id",
	} {
		request := httptest.NewRequest(http.MethodPost, "/v1/routing/simulate-v2?"+query, strings.NewReader("{}"))
		reply := httptest.NewRecorder()
		handler().ServeHTTP(reply, request)
		if reply.Code != http.StatusBadRequest {
			t.Errorf("%s: got %d, expected 400", query, reply.Code)
		}
	}
}

func TestValidationCommandUnavailableLogsStageAndReason(t *testing.T) {
	var output bytes.Buffer
	previousLogger := slog.Default()
	slog.SetDefault(slog.New(slog.NewJSONHandler(&output, nil)))
	t.Cleanup(func() { slog.SetDefault(previousLogger) })

	expired, cancelExpired := context.WithDeadline(t.Context(), time.Now().Add(-time.Second))
	defer cancelExpired()
	canceled, cancel := context.WithCancel(t.Context())
	cancel()

	for _, tc := range []struct {
		stage        string
		ctx          context.Context
		reason       string
		checkRuntime bool
	}{
		{"compile_profile", expired, "deadline_exceeded", false},
		{"check_opensips", canceled, "request_canceled", false},
		{"check_opensips", t.Context(), "subprocess_unavailable", false},
		{"check_opensips", expired, "deadline_exceeded", true},
	} {
		t.Run(tc.stage+"/"+tc.reason, func(t *testing.T) {
			output.Reset()
			if tc.checkRuntime {
				reply := httptest.NewRecorder()
				validateOpenSIPS(tc.ctx, reply, t.TempDir(), []byte("private configuration content"))
				if reply.Code != http.StatusServiceUnavailable || reply.Body.String() != "{\"error\":\"OpenSIPS validation unavailable\"}\n" {
					t.Fatalf("unexpected status or body: %d %q", reply.Code, reply.Body.String())
				}
			} else {
				logValidationCommandUnavailable(tc.ctx, tc.stage, time.Now().Add(-time.Second))
			}
			var entry map[string]any
			if err := json.Unmarshal(output.Bytes(), &entry); err != nil {
				t.Fatal(err)
			}
			if len(entry) != 6 || entry["level"] != "WARN" || entry["stage"] != tc.stage || entry["reason"] != tc.reason {
				t.Fatalf("unexpected validation log: %s", output.Bytes())
			}
			if elapsed, ok := entry["elapsed_ms"].(float64); !ok || elapsed < 0 || (!tc.checkRuntime && elapsed < 1000) {
				t.Fatalf("invalid elapsed time in validation log: %s", output.Bytes())
			}
			if strings.Contains(output.String(), "private configuration content") {
				t.Fatal("validation log leaked configuration contents")
			}
		})
	}
}

func TestCompilerDiagnosticsBufferCapsOutputAndPreservesOverflow(t *testing.T) {
	const limit = configuration.MaxCompilerDiagnosticsBytes
	output := strings.Repeat("x", limit*3)
	var buffer compilerDiagnosticsBuffer
	copied, err := io.Copy(&buffer, strings.NewReader(output))
	if err != nil || copied != int64(len(output)) {
		t.Fatalf("capture interrupted the compiler: %d bytes, %v", copied, err)
	}
	if buffer.buffer.Len() != limit+1 {
		t.Fatalf("capture retained %d bytes; expected one byte beyond the limit", buffer.buffer.Len())
	}
}
