package main

import (
	"io"
	"strings"
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/configuration"
)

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
