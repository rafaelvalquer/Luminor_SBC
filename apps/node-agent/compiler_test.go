package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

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
