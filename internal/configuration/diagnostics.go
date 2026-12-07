package configuration

import (
	"bytes"
	"encoding/json"
	"io"
	"regexp"
	"strings"
	"unicode"
	"unicode/utf8"
)

const (
	CompilerRejectedMessage     = "profile rejected by compiler"
	MaxCompilerDiagnosticsBytes = 4096
	maxCompilerDiagnostics      = 8
)

var diagnosticFieldPattern = regexp.MustCompile(`^[a-z_][a-z0-9_]*(\[[0-9]{1,4}\])?(\.[a-z_][a-z0-9_]*(\[[0-9]{1,4}\])?)*$`)
var egressDiagnosticFieldPattern = regexp.MustCompile(`^egress_number_policies\.[a-z][a-z0-9_-]{0,31}(\.[ab](\.[a-z_][a-z0-9_]*)*)?$`)
var diagnosticCodePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,47}$`)

type CompilerDiagnostic struct {
	Field   string `json:"field"`
	Code    string `json:"code"`
	Message string `json:"message"`
}

type CompilerRejection struct {
	Error       string               `json:"error"`
	Diagnostics []CompilerDiagnostic `json:"diagnostics,omitempty"`
}

func ReadCompilerDiagnostics(input io.Reader) []CompilerDiagnostic {
	data, err := io.ReadAll(io.LimitReader(input, MaxCompilerDiagnosticsBytes+1))
	if err != nil || len(data) > MaxCompilerDiagnosticsBytes || !utf8.Valid(data) {
		return nil
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.DisallowUnknownFields()
	var rejection CompilerRejection
	if decoder.Decode(&rejection) != nil || decoder.Decode(&struct{}{}) != io.EOF ||
		rejection.Error != CompilerRejectedMessage || len(rejection.Diagnostics) > maxCompilerDiagnostics {
		return nil
	}
	for _, diagnostic := range rejection.Diagnostics {
		message := diagnostic.Message
		validField := diagnosticFieldPattern.MatchString(diagnostic.Field) || egressDiagnosticFieldPattern.MatchString(diagnostic.Field)
		if len(diagnostic.Field) > 128 || !validField ||
			!diagnosticCodePattern.MatchString(diagnostic.Code) || len(message) == 0 ||
			len(message) > 256 || strings.TrimSpace(message) != message ||
			strings.ContainsAny(message, "/\\<>") ||
			strings.ContainsFunc(message, func(r rune) bool { return !unicode.IsPrint(r) }) {
			return nil
		}
	}
	return rejection.Diagnostics
}
