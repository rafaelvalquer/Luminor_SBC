package main

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestCompiledSecurityDeclarations(t *testing.T) {
	const fixture = `
    # BEGIN ingress policy
    if ($si == "192.0.2.10" && $socket_in(proto) == "UDP" && $sp == 5060) {
        $var(ingress_trunk) = "fixture-trunk";
    }
    if ($si == "192.0.2.11" && $socket_in(proto) == "TLS") {
        $var(ingress_trunk) = "fixture-tls";
    }
    if ($var(ingress_trunk) == "") {
        send_reply(403, "Forbidden");
        exit;
    }
    # END ingress policy
    $var(digest_password) = $env(FIXTURE_SECRET);
    proxy_challenge("fixture-private", "auth", "SHA-256");
    if (!rl_check("luminor_global_ingress", 18, "SBT")) {
    if ($var(ingress_trunk) == "fixture-trunk" && !rl_check("luminor_ingress_fixture-trunk", 7, "SBT")) {
    if ($var(admission_direction) == "inbound" && !rl_check("luminor_direction_inbound", 11, "SBT")) {
    $var(route_group_max_caps) = 0;
    $var(route_group_max_caps) = 5;
    $var(route_group_pipe) = "luminor_route_group_fixture-group";
    $var(route_group_max_caps) = 5;
    $var(route_group_pipe) = "luminor_route_group_fixture-group";
    if ($var(route_group_max_caps) > 0 && !rl_check($var(route_group_pipe), $var(route_group_max_caps), "SBT")) {
    if (!b2b_reserve_session(0, 2, 3, 40)) {
    if (!b2b_reserve_session_vector("0:2,3:8,4:21,5:1,6:17")) {
`
	declared := compiledSecurityDeclarations(fixture)
	if declared == nil {
		t.Fatal("compiled policy unavailable")
	}
	if declared.IngressSourceRules != 2 || !declared.UnmatchedSourceDenied || declared.DigestSHA256Rules != 1 {
		t.Fatalf("unexpected ingress policy: %+v", declared)
	}
	for scope, want := range map[string]int64{"global": 18, "ingress": 7, "direction": 11, "route_group": 5} {
		if observed := declared.CallRateLimits[scope]; observed != (limitRange{1, want, want}) {
			t.Fatalf("scope=%s, caps=%+v", scope, observed)
		}
	}
	if declared.SessionPolicies != 2 || declared.SessionQuotas != (limitRange{7, 1, 40}) {
		t.Fatalf("unexpected session limits: %+v", declared)
	}
	raw, err := json.Marshal(declared)
	if err != nil {
		t.Fatal(err)
	}
	for _, private := range []string{"fixture-", "192.0.2.", "FIXTURE_SECRET"} {
		if strings.Contains(string(raw), private) {
			t.Fatal("projection included a sensitive field")
		}
	}
}

func TestUnrecognizedSecurityDeclarations(t *testing.T) {
	for _, fixture := range []string{
		"if ($si != \"192.0.2.10\") {\n send_reply(403, \"Forbidden\");\n exit;\n}",
		"# BEGIN ingress policy\nif ($si == \"192.0.2.10\" && $socket_in(proto) == \"UDP\" && $sp == 5060) {\n}\n# END ingress policy",
	} {
		if declared := compiledSecurityDeclarations(fixture); declared != nil {
			t.Fatal("unrecognized policy produced a declaration")
		}
	}
}
