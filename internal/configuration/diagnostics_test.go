package configuration

import (
	"strings"
	"testing"
)

func TestReadCompilerDiagnostics(t *testing.T) {
	const diagnostic = `{"field":"routing_v2.routes[0].match","code":"invalid_route_plan","message":"choose a source"}`
	const envelope = `{"error":"profile rejected by compiler","diagnostics":[` + diagnostic + `]}`
	tests := []struct {
		name string
		body string
	}{
		{"legacy", `{"error":"profile rejected by compiler"}`},
		{"raw compiler output", "FAIL: could not open file"},
		{"unknown field", strings.Replace(envelope, `"message":`, `"trace":"details","message":`, 1)},
		{"wrong error", strings.Replace(envelope, CompilerRejectedMessage, "internal exception", 1)},
		{"trailing JSON", envelope + `{}`},
		{"invalid field", strings.Replace(envelope, "routing_v2.routes[0].match", "routing_v2.routes[*].match", 1)},
		{"invalid egress field", strings.Replace(envelope, "routing_v2.routes[0].match", "egress_number_policies.operator-a.a.bad-field", 1)},
		{"invalid code", strings.Replace(envelope, "invalid_route_plan", "invalid RoutePlan", 1)},
		{"internal path", strings.Replace(envelope, "choose a source", "error at /etc/luminor/engine.cfg", 1)},
		{"controls", strings.Replace(envelope, "choose a source", `bad\u000aline`, 1)},
		{"too many items", `{"error":"profile rejected by compiler","diagnostics":[` + strings.Repeat(diagnostic+",", 8) + diagnostic + `]}`},
		{"oversized message", strings.Replace(envelope, "choose a source", strings.Repeat("a", 257), 1)},
		{"oversized body", envelope + strings.Repeat(" ", MaxCompilerDiagnosticsBytes)},
	}
	diagnostics := ReadCompilerDiagnostics(strings.NewReader(envelope))
	if len(diagnostics) != 1 || diagnostics[0] != (CompilerDiagnostic{
		Field: "routing_v2.routes[0].match", Code: "invalid_route_plan", Message: "choose a source",
	}) {
		t.Fatalf("valid diagnostics lost: %+v", diagnostics)
	}
	const egressField = "egress_number_policies.operator-a.b.manipulation.value"
	egress := strings.Replace(envelope, "routing_v2.routes[0].match", egressField, 1)
	if diagnostics := ReadCompilerDiagnostics(strings.NewReader(egress)); len(diagnostics) != 1 || diagnostics[0].Field != egressField {
		t.Fatalf("valid egress diagnostic lost: %+v", diagnostics)
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			if diagnostics := ReadCompilerDiagnostics(strings.NewReader(test.body)); len(diagnostics) != 0 {
				t.Fatalf("unexpected diagnostics: %+v", diagnostics)
			}
		})
	}
}
