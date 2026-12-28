//go:build linux

package main

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const (
	testCdrSubscription     = "    subscribe_event(\"E_LUMINOR_CDR_JOURNAL\", \"flatstore:/var/lib/luminor-observability/cdr/events.log\");"
	testRoutingSubscription = "    subscribe_event(\"E_LUMINOR_ROUTING_ATTEMPT\", \"flatstore:/var/lib/luminor-observability/routing/events.log\");"
	testCdrReplayGauge      = "luminor_sbc_cdr_journal_replay_up"
	testRoutingReplayGauge  = "luminor_sbc_routing_trace_journal_replay_up"
	testMetricsContentType  = "text/plain; version=0.0.4; charset=utf-8"
)

func TestMediaCodecHistoryRequirements(t *testing.T) {
	const standard = `{"observability":{"level":"standard"}}`
	const enabled = `{"observability":{"level":"standard","media_codec_history":true}}`
	const disabled = `{"observability":{"level":"standard","media_codec_history":false}}`
	legacy := strings.Join([]string{testCdrSubscription, testRoutingSubscription}, "\n")
	mediaSubscription := strings.Replace(testRoutingSubscription, "E_LUMINOR_ROUTING_ATTEMPT", mediaObservationEvent, 1)
	companion := legacy + "\n" + mediaSubscription
	full := strings.Join([]string{mediaCodecRequirement, mediaCodecParameter, companion}, "\n")

	for _, test := range []struct {
		name, profile, artifact string
		wantEnabled, wantError  bool
	}{
		{"legacy profile", "{}", companion, false, false},
		{"absent flag", standard, companion, false, false},
		{"explicitly disabled", disabled, companion, false, false},
		{"declared and compiled", enabled, full, true, false},
		{"undeclared m3 artifact", "{}", full, false, true},
		{"disabled m3 artifact", disabled, full, false, true},
		{"essential m3", `{"observability":{"level":"essential","media_codec_history":true}}`, full, false, true},
		{"null flag", `{"observability":{"level":"standard","media_codec_history":null}}`, companion, false, true},
		{"string flag", `{"observability":{"level":"standard","media_codec_history":"true"}}`, full, false, true},
		{"missing marker", enabled, mediaCodecParameter + "\n" + companion, false, true},
		{"undeclared marker", standard, mediaCodecRequirement + "\n" + companion, false, true},
		{"missing parameter", enabled, mediaCodecRequirement + "\n" + companion, false, true},
		{"undeclared parameter", standard, mediaCodecParameter + "\n" + companion, false, true},
		{"noncanonical parameter", standard, strings.Replace(mediaCodecParameter, "modparam(", "modparam (", 1) + "\n" + companion, false, true},
		{"duplicate marker", enabled, mediaCodecRequirement + "\n" + full, false, true},
		{"duplicate parameter", enabled, mediaCodecParameter + "\n" + full, false, true},
		{"missing media subscription", enabled, strings.Replace(full, mediaSubscription, "", 1), false, true},
		{"duplicate media subscription", enabled, full + "\n" + mediaSubscription, false, true},
		{"different media journal", enabled, strings.Replace(full, mediaSubscription,
			strings.Replace(mediaSubscription, "/routing/events.log", "/media/events.log", 1), 1), false, true},
		{"ambiguous media journal", enabled, full + "\n" + strings.Replace(mediaSubscription, "flatstore:", "", 1), false, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			policy, err := observabilityRequirements([]byte(test.profile), test.artifact)
			if (err != nil) != test.wantError || policy.mediaCodecHistory != test.wantEnabled {
				t.Fatalf("media codec history = %t, error = %v; want %t, error = %t",
					policy.mediaCodecHistory, err, test.wantEnabled, test.wantError)
			}
		})
	}
	policy, err := observabilityRequirements([]byte(enabled), full)
	if err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(full)); err != nil {
		t.Fatalf("compatible runtime was rejected: %v", err)
	}
	for _, runtime := range []string{companion, strings.Replace(full, mediaCodecParameter, "", 1),
		strings.Replace(full, mediaSubscription, "", 1)} {
		if err := policy.runtimeReady([]byte(runtime)); err == nil {
			t.Fatal("runtime with m3 emission or its subscription suppressed was accepted")
		}
	}
}

func TestMediaRefusalHistoryRequirements(t *testing.T) {
	const enabled = `{"observability":{"level":"standard","media_offer_refusal_history":true}}`
	const disabled = `{"observability":{"level":"standard","media_offer_refusal_history":false}}`
	const codecOnly = `{"observability":{"level":"standard","media_codec_history":true}}`
	const both = `{"observability":{"level":"standard","media_codec_history":true,"media_offer_refusal_history":true}}`
	mediaSubscription := strings.Replace(testRoutingSubscription, "E_LUMINOR_ROUTING_ATTEMPT", mediaObservationEvent, 1)
	legacy := strings.Join([]string{testCdrSubscription, testRoutingSubscription, mediaSubscription}, "\n")
	codecs := strings.Join([]string{mediaCodecRequirement, mediaCodecParameter, legacy}, "\n")
	refusals := strings.Join([]string{mediaRefusalRequirement, mediaRefusalParameter, legacy}, "\n")
	combined := strings.Join([]string{mediaRefusalRequirement, mediaRefusalParameter, codecs}, "\n")
	for _, test := range []struct {
		name, profile, artifact     string
		wantCodec, wantRefusal, bad bool
	}{
		{"legacy", "{}", legacy, false, false, false},
		{"disabled", disabled, legacy, false, false, false},
		{"only m3", codecOnly, codecs, true, false, false},
		{"only mf1", enabled, refusals, false, true, false},
		{"both", both, combined, true, true, false},
		{"undeclared mf1", codecOnly, combined, false, false, true},
		{"legacy profile with mf1", "{}", refusals, false, false, true},
		{"essential mf1", `{"observability":{"level":"essential","media_offer_refusal_history":true}}`, refusals, false, false, true},
		{"null flag", `{"observability":{"level":"standard","media_offer_refusal_history":null}}`, legacy, false, false, true},
		{"string flag", `{"observability":{"level":"standard","media_offer_refusal_history":"true"}}`, legacy, false, false, true},
		{"marker alone", enabled, mediaRefusalRequirement + "\n" + legacy, false, false, true},
		{"parameter alone", enabled, mediaRefusalParameter + "\n" + legacy, false, false, true},
		{"duplicated parameter", enabled, mediaRefusalParameter + "\n" + refusals, false, false, true},
		{"missing shared subscription", both, strings.Replace(combined, mediaSubscription, "", 1), false, false, true},
		{"different media journal", enabled, strings.Replace(refusals, mediaSubscription,
			strings.Replace(mediaSubscription, "/routing/events.log", "/media/events.log", 1), 1), false, false, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			policy, err := observabilityRequirements([]byte(test.profile), test.artifact)
			if (err != nil) != test.bad || policy.mediaCodecHistory != test.wantCodec || policy.mediaRefusalHistory != test.wantRefusal {
				t.Fatalf("m3=%t mf1=%t error=%v, want m3=%t mf1=%t error=%t",
					policy.mediaCodecHistory, policy.mediaRefusalHistory, err, test.wantCodec, test.wantRefusal, test.bad)
			}
		})
	}
	policy, err := observabilityRequirements([]byte(both), combined)
	if err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(combined)); err != nil {
		t.Fatalf("runtime with both formats rejected: %v", err)
	}
	for _, runtime := range []string{codecs, refusals, strings.Replace(combined, mediaRefusalParameter, "", 1)} {
		if err := policy.runtimeReady([]byte(runtime)); err == nil {
			t.Fatal("runtime with missing emission was accepted")
		}
	}
}

func TestObservabilityRequirements(t *testing.T) {
	for _, test := range []struct {
		name        string
		profile     string
		artifact    string
		wantCDR     bool
		wantRouting bool
		wantLadder  bool
		wantError   bool
	}{
		{name: "legacy leaves old instrumentation optional", profile: "{}",
			artifact: testCdrSubscription + "\n" + testRoutingSubscription},
		{name: "null declaration", profile: "{\"observability\":null}", wantError: true},
		{name: "essential requires CDR", profile: "{\"observability\":{\"level\":\"essential\"}}",
			artifact: testCdrSubscription, wantCDR: true},
		{name: "essential without candidate subscription", profile: "{\"observability\":{\"level\":\"essential\"}}",
			artifact: "    # " + testCdrSubscription, wantError: true},
		{name: "standard requires both journals", profile: "{\"observability\":{\"level\":\"standard\"}}",
			artifact: testCdrSubscription + "\n" + testRoutingSubscription, wantCDR: true, wantRouting: true},
		{name: "standard requires the declared ladder", profile: "{\"observability\":{\"level\":\"standard\",\"sip_ladder_trunks\":[\"pbx\"]}}",
			artifact: "socket=hep_udp:127.0.0.1:9061\n" + testCdrSubscription + "\n" + testRoutingSubscription,
			wantCDR:  true, wantRouting: true, wantLadder: true},
		{name: "standard without routing subscription", profile: "{\"observability\":{\"level\":\"standard\"}}",
			artifact: testCdrSubscription, wantError: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			policy, err := observabilityRequirements([]byte(test.profile), test.artifact)
			if (err != nil) != test.wantError {
				t.Fatalf("observabilityRequirements error = %v, want error = %t", err, test.wantError)
			}
			if test.wantError {
				return
			}
			if (policy.cdrSubscription != "") != test.wantCDR ||
				(policy.routingSubscription != "") != test.wantRouting || policy.ladder != test.wantLadder {
				t.Fatalf("observabilityRequirements returned unexpected policy %+v", policy)
			}
		})
	}
}

func TestObservabilityRuntimeReady(t *testing.T) {
	if err := (observabilityPolicy{}).runtimeReady(nil); err != nil {
		t.Fatalf("legacy runtime must work without journal subscriptions: %v", err)
	}

	const profile = "{\"observability\":{\"level\":\"standard\"}}"
	artifact := "startup_route {\n" + testCdrSubscription + "\n" + testRoutingSubscription + "\n}\n"
	policy, err := observabilityRequirements([]byte(profile), artifact)
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		name      string
		config    string
		wantError bool
	}{
		{name: "runtime retains both candidate subscriptions", config: "mpath=\"/opt/opensips/\"\n" + artifact},
		{name: "routing guard removed subscription", config: strings.Replace(artifact, testRoutingSubscription+"\n", "", 1), wantError: true},
		{name: "CDR subscription commented", config: strings.Replace(artifact, testCdrSubscription, "    # "+testCdrSubscription, 1), wantError: true},
		{name: "CDR points to a different journal", config: strings.Replace(artifact, "/cdr/events.log", "/cdr/other.log", 1), wantError: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			if err := policy.runtimeReady([]byte(test.config)); (err != nil) != test.wantError {
				t.Fatalf("runtimeReady error = %v, want error = %t", err, test.wantError)
			}
		})
	}
}

func TestRTCPWindowDeploymentReadiness(t *testing.T) {
	const env = "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"
	const profile = `{"observability":{"level":"standard"}}`
	const journal = "/var/lib/luminor-observability/rtcp-window/events.log"
	const enable = `modparam("rtp_relay", "media_rtcp_windows", 2)`
	const subscribe = `    subscribe_event("E_LUMINOR_RTCP_WINDOW", "flatstore:` + journal + `");`
	artifact := testCdrSubscription + "\n" + testRoutingSubscription
	t.Setenv(env, journal)
	policy, err := observabilityRequirements([]byte(profile), artifact)
	if err != nil || policy.rtcpWindowJournal != journal {
		t.Fatalf("unexpected W2 policy %+v, error %v", policy, err)
	}
	if err := policy.runtimeReady([]byte(artifact + "\n" + enable + "\n" + subscribe)); err != nil {
		t.Fatal(err)
	}
	for _, degraded := range []string{artifact, artifact + "\n" + subscribe, artifact + "\n" + enable} {
		if err := policy.runtimeReady([]byte(degraded)); err == nil {
			t.Fatal("RTCP W2 runtime was accepted without both required directives")
		}
	}
	if _, err := observabilityRequirements([]byte("{}"), artifact); err == nil {
		t.Fatal("legacy profile was accepted while W2 is provisioned")
	}
	t.Setenv(env, "/another-mount/rtcp-window/events.log")
	if _, err := observabilityRequirements([]byte(profile), artifact); err == nil {
		t.Fatal("W2 journal on another mount was accepted")
	}
}

func TestDeferredRTCPWindowDeploymentReadiness(t *testing.T) {
	const profile = `{"observability":{"level":"standard"}}`
	const journal = "/var/lib/luminor-observability/rtcp-window/events.log"
	const transactions = `modparam("rtp_relay", "codec_transactions", 1)`
	const deferred = `modparam("rtp_relay", "codec_deferred_reoffers", 1)`
	artifact := testCdrSubscription + "\n" + testRoutingSubscription
	t.Setenv("LUMINOR_RTCP_W2_DEFERRED", "1")
	t.Setenv("LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL", "")
	if _, err := observabilityRequirements([]byte(profile), artifact); err == nil {
		t.Fatal("deferred selection without W2 journal was accepted")
	}
	t.Setenv("LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL", journal)
	policy, err := observabilityRequirements([]byte(profile), artifact)
	if err != nil || !policy.rtcpDeferredReoffer {
		t.Fatalf("expected deferred W2 policy, got %+v, error %v", policy, err)
	}
	base := artifact + "\n" + `modparam("rtp_relay", "media_rtcp_windows", 2)` +
		"\n" + `    subscribe_event("E_LUMINOR_RTCP_WINDOW", "flatstore:` + journal + `");`
	if err := policy.runtimeReady([]byte(base + "\n" + transactions + "\n" + deferred)); err != nil {
		t.Fatal(err)
	}
	for _, incomplete := range []string{
		base, base + "\n" + transactions, base + "\n" + deferred,
		base + "\n" + transactions + "\n" + deferred + "\n" + deferred,
		artifact + "\n" + transactions + "\n" + deferred,
	} {
		if err := policy.runtimeReady([]byte(incomplete)); err == nil {
			t.Fatal("readiness accepted an incomplete or ambiguous deferred W2 runtime")
		}
	}
	t.Setenv("LUMINOR_RTCP_W2_DEFERRED", "yes")
	if _, err := observabilityRequirements([]byte(profile), artifact); err == nil {
		t.Fatal("invalid deferred selection was accepted")
	}
}

func TestJournalFileReady(t *testing.T) {
	dir := t.TempDir()
	active := filepath.Join(dir, "events.log")
	linked := filepath.Join(dir, "linked.log")
	symlink := filepath.Join(dir, "symlink.log")
	if err := os.WriteFile(active, nil, 0600); err != nil {
		t.Fatal(err)
	}
	if journalFileReady(active) {
		t.Fatal("a journal without the prescribed group read permission was accepted")
	}
	if err := os.Chmod(active, 0640); err != nil {
		t.Fatal(err)
	}
	if !journalFileReady(active) {
		t.Fatal("a regular, single-link journal in mode 0640 was rejected")
	}
	if err := os.Symlink(active, symlink); err != nil {
		t.Fatal(err)
	}
	if journalFileReady(symlink) {
		t.Fatal("a symbolic link was accepted as a journal")
	}
	if err := os.Link(active, linked); err != nil {
		t.Fatal(err)
	}
	if journalFileReady(active) || journalFileReady(linked) {
		t.Fatal("a multiply linked journal was accepted")
	}
}

func TestReadReplayMetrics(t *testing.T) {
	valid := "# HELP " + testCdrReplayGauge + " Journal replay status.\n" +
		testCdrReplayGauge + " 1\n" + testRoutingReplayGauge + " 1\n" +
		"luminor_sbc_cdr_unrelated_total 6\n"
	for _, test := range []struct {
		name        string
		status      int
		contentType string
		body        string
		canceled    bool
		timeout     bool
		wantError   bool
	}{
		{name: "targets are fresh", status: http.StatusOK, contentType: testMetricsContentType, body: valid},
		{name: "unavailable endpoint", status: http.StatusServiceUnavailable, contentType: testMetricsContentType, body: valid, wantError: true},
		{name: "wrong media type", status: http.StatusOK, contentType: "application/json", body: valid, wantError: true},
		{name: "missing version", status: http.StatusOK, contentType: "text/plain", body: valid, wantError: true},
		{name: "missing gauge", status: http.StatusOK, contentType: testMetricsContentType, body: testCdrReplayGauge + " 1\n", wantError: true},
		{name: "stale gauge", status: http.StatusOK, contentType: testMetricsContentType,
			body: strings.Replace(valid, testRoutingReplayGauge+" 1\n", testRoutingReplayGauge+" 0\n", 1), wantError: true},
		{name: "nonliteral value", status: http.StatusOK, contentType: testMetricsContentType,
			body: strings.Replace(valid, testCdrReplayGauge+" 1\n", testCdrReplayGauge+" 1.0\n", 1), wantError: true},
		{name: "duplicate requested gauge", status: http.StatusOK, contentType: testMetricsContentType, body: valid + testCdrReplayGauge + " 1\n", wantError: true},
		{name: "malformed duplicate", status: http.StatusOK, contentType: testMetricsContentType, body: valid + testCdrReplayGauge + "\n", wantError: true},
		{name: "labeled lookalike", status: http.StatusOK, contentType: testMetricsContentType,
			body: strings.Replace(valid, testRoutingReplayGauge+" 1\n", testRoutingReplayGauge+"{state=\"ok\"} 1\n", 1), wantError: true},
		{name: "oversized response", status: http.StatusOK, contentType: testMetricsContentType, body: valid + strings.Repeat("# padding\n", 200_000), wantError: true},
		{name: "canceled request", status: http.StatusOK, contentType: testMetricsContentType, body: valid, canceled: true, wantError: true},
		{name: "response exceeds deadline", timeout: true, wantError: true},
	} {
		t.Run(test.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method != http.MethodGet || r.URL.Path != "/routing/metrics" {
					t.Errorf("unexpected metrics request: %s %s", r.Method, r.URL.Path)
				}
				if test.timeout {
					<-r.Context().Done()
					return
				}
				w.Header().Set("Content-Type", test.contentType)
				w.WriteHeader(test.status)
				_, _ = w.Write([]byte(test.body))
			}))
			defer server.Close()
			transport := &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
				return (&net.Dialer{}).DialContext(ctx, "tcp", server.Listener.Addr().String())
			}}
			defer transport.CloseIdleConnections()
			client := &http.Client{Transport: transport}
			deadline := 2 * time.Second
			if test.timeout {
				deadline = 100 * time.Millisecond
			}
			ctx, cancel := context.WithTimeout(t.Context(), deadline)
			defer cancel()
			if test.canceled {
				cancel()
			}

			err := readReplayMetrics(ctx, client, "/routing/metrics", testCdrReplayGauge, testRoutingReplayGauge)
			if (err != nil) != test.wantError {
				t.Fatalf("readReplayMetrics error = %v, want error = %t", err, test.wantError)
			}
		})
	}
}

func TestRuntimeVerifiesLadderEmission(t *testing.T) {
	const cdr = `subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:/tmp/events.log");`
	const socket = "socket=hep_udp:127.0.0.1:9061"
	const trace = `trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));`
	policy := observabilityPolicy{cdrSubscription: cdr, ladder: true}
	if err := policy.runtimeReady([]byte(cdr + "\n" + socket + "\n    " + trace)); err != nil {
		t.Fatal(err)
	}
	for _, config := range []string{cdr + "\n" + socket, cdr + "\n# " + socket + "\n" + trace} {
		if policy.runtimeReady([]byte(config)) == nil {
			t.Fatal("inactive SIP Ladder emission was accepted")
		}
	}
}

func TestSelectedLadderContextRequiresEnrichedRuntime(t *testing.T) {
	t.Setenv("LUMINOR_SIP_LADDER_BIND_CONTEXT", "1")
	profile := `{"observability":{"level":"standard","sip_ladder_trunks":["pbx"]}}`
	artifact := strings.Join([]string{
		testCdrSubscription, testRoutingSubscription, "socket=hep_udp:127.0.0.1:9061",
		`trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));`,
	}, "\n")
	policy, err := observabilityRequirements([]byte(profile), artifact)
	if err != nil {
		t.Fatal(err)
	}
	if !policy.ladderBindContext || policy.runtimeReady([]byte(artifact)) == nil {
		t.Fatal("selected listener context accepted a legacy runtime")
	}
	if err := policy.runtimeReady([]byte(artifact + "\n# luminor-ladder-bind-context: b1\n")); err != nil {
		t.Fatal(err)
	}
}

func TestNamedLadderContextRequiresB2ArtifactAndRuntime(t *testing.T) {
	t.Setenv("LUMINOR_SIP_LADDER_BIND_CONTEXT", "0")
	profile := []byte(`{"sip_listeners":{"access":{"bind":"192.168.56.20","transport":"udp","port":5062}},"observability":{"level":"standard","sip_ladder_trunks":["pbx"]}}`)
	legacy := strings.Join([]string{
		testCdrSubscription, testRoutingSubscription, "socket=hep_udp:127.0.0.1:9061",
		`trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));`,
	}, "\n")
	artifact := ladderV2Requirement + "\n" + legacy
	if _, err := observabilityRequirements(profile, legacy); err == nil {
		t.Fatal("named listeners accepted an artifact without its version marker")
	}
	policy, err := observabilityRequirements(profile, artifact)
	if err != nil || policy.ladderContextVersion() != "b2" {
		t.Fatalf("named listeners did not select b2: %v", err)
	}
	if err := policy.runtimeReady([]byte(artifact + "\n# luminor-ladder-bind-context: b1\n")); err == nil {
		t.Fatal("named listeners accepted the b1 runtime")
	}
	if err := policy.runtimeReady([]byte(artifact + "\n# luminor-ladder-bind-context: b2\n")); err != nil {
		t.Fatal(err)
	}
}

func TestDeclaredCDRFrameRequiresMatchingArtifact(t *testing.T) {
	const v2 = `{"observability":{"level":"essential","cdr_journal_format":"v2"}}`
	const v1 = `{"observability":{"level":"essential","cdr_journal_format":"v1"}}`
	legacy := testCdrSubscription + "\n"
	framed := cdrFrameRequirement + "\n" + legacy + "    " + cdrFrameEmitter + "\n"
	for _, fixture := range []struct {
		name    string
		profile string
		config  string
		ok      bool
	}{
		{"v1 default", `{"observability":{"level":"essential"}}`, legacy, true},
		{"v1 explicit", v1, legacy, true},
		{"v2 declared", v2, framed, true},
		{"v2 without marker", v2, legacy + cdrFrameEmitter + "\n", false},
		{"v2 without emitter", v2, cdrFrameRequirement + "\n" + legacy, false},
		{"v2 duplicate capability", v2, cdrFrameRequirement + "\n" + framed, false},
		{"v2 missing subscription", v2, cdrFrameRequirement + "\n" + cdrFrameEmitter, false},
		{"undeclared framed artifact", `{}`, framed, false},
		{"v1 has framed artifact", v1, framed, false},
		{"future version", `{"observability":{"level":"essential","cdr_journal_format":"v3"}}`, legacy, false},
		{"null version", `{"observability":{"level":"essential","cdr_journal_format":null}}`, legacy, false},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			policy, err := observabilityRequirements([]byte(fixture.profile), fixture.config)
			if (err == nil) != fixture.ok {
				t.Fatalf("observabilityRequirements = %+v, %v", policy, err)
			}
			if fixture.ok && policy.framedCDR != (fixture.profile == v2) {
				t.Fatalf("unexpected writer format: %+v", policy)
			}
		})
	}
	policy, err := observabilityRequirements([]byte(v2), framed)
	if err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(framed)); err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(legacy)); err == nil {
		t.Fatal("runtime without framed emitter passed a v2 readiness check")
	}
}

func TestDeclaredRoutingAdmissionRequiresSameJournalInArtifactAndRuntime(t *testing.T) {
	const profile = `{"observability":{"level":"standard","routing_journal_format":"r2","routing_admission":true}}`
	const disabled = `{"observability":{"level":"standard","routing_journal_format":"r2","routing_admission":false}}`
	base := routingR2Requirement + "\n" + testCdrSubscription + "\n" + testRoutingSubscription + "\n" +
		routingR2Emitter + "fixture-node|\n"
	admissionSubscription := strings.Replace(testRoutingSubscription, "E_LUMINOR_ROUTING_ATTEMPT", routingAdmissionEvent, 1)
	admission := base + routingAdmissionRequirement + "\n" +
		`pv_printf($avp(admission_trace_row), "a1|fixture-node|");` + "\n" +
		`raise_event("E_LUMINOR_ROUTING_ADMISSION", , $avp(admission_trace_row));` + "\n" + admissionSubscription + "\n"
	policy, err := observabilityRequirements([]byte(profile), admission)
	if err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(admission)); err != nil {
		t.Fatal(err)
	}
	for _, invalid := range []string{
		base,
		strings.ReplaceAll(admission, admissionSubscription, ""),
		strings.ReplaceAll(admission, admissionSubscription, strings.ReplaceAll(admissionSubscription, "flatstore:/", "flatstore:/other/")),
		admission + admissionSubscription + "\n",
		strings.ReplaceAll(admission, "a1|", "a2|"),
	} {
		if _, err := observabilityRequirements([]byte(profile), invalid); err == nil {
			t.Fatal("invalid admission artifact accepted")
		}
		if err := policy.runtimeReady([]byte(invalid)); err == nil {
			t.Fatal("invalid admission runtime accepted")
		}
	}
	for _, invalid := range []string{
		disabled,
		strings.ReplaceAll(profile, ":true", ":null"),
		strings.ReplaceAll(profile, ":true", `:"true"`),
		strings.ReplaceAll(profile, `"r2"`, `"r1"`),
		strings.ReplaceAll(profile, `"standard"`, `"essential"`),
	} {
		if _, err := observabilityRequirements([]byte(invalid), admission); err == nil {
			t.Fatalf("admission artifact accepted for incompatible policy %s", invalid)
		}
	}
	if _, err := observabilityRequirements([]byte(disabled), base); err != nil {
		t.Fatal(err)
	}
}

func TestDeclaredRoutingR2RequiresMatchingArtifact(t *testing.T) {
	const r1 = `{"observability":{"level":"standard","routing_journal_format":"r1"}}`
	const r2 = `{"observability":{"level":"standard","routing_journal_format":"r2"}}`
	legacy := testCdrSubscription + "\n" + testRoutingSubscription + "\n"
	emitter := "    " + routingR2Emitter + `field", "value");` + "\n"
	provenance := routingR2Requirement + "\n" + legacy + emitter
	for _, fixture := range []struct {
		name, profile, config string
		ok                    bool
	}{
		{"default", `{"observability":{"level":"standard"}}`, legacy, true},
		{"explicit r1", r1, legacy, true},
		{"explicit r2", r2, provenance, true},
		{"missing marker", r2, legacy + emitter, false},
		{"missing emitter", r2, routingR2Requirement + "\n" + legacy, false},
		{"duplicate marker", r2, routingR2Requirement + "\n" + provenance, false},
		{"duplicate emitter", r2, provenance + emitter, false},
		{"missing subscription", r2, strings.ReplaceAll(provenance, testRoutingSubscription, ""), false},
		{"undeclared r2", `{}`, provenance, false},
		{"r1 with r2 artifact", r1, provenance, false},
		{"essential r2", `{"observability":{"level":"essential","routing_journal_format":"r2"}}`, provenance, false},
		{"null", `{"observability":{"level":"standard","routing_journal_format":null}}`, legacy, false},
		{"unknown", `{"observability":{"level":"standard","routing_journal_format":"r4"}}`, legacy, false},
	} {
		t.Run(fixture.name, func(t *testing.T) {
			policy, err := observabilityRequirements([]byte(fixture.profile), fixture.config)
			if (err == nil) != fixture.ok || (fixture.ok && policy.routingR2 != (fixture.profile == r2)) {
				t.Fatalf("observabilityRequirements = %+v, %v", policy, err)
			}
		})
	}
	policy, err := observabilityRequirements([]byte(r2), provenance)
	if err != nil {
		t.Fatal(err)
	}
	if err := policy.runtimeReady([]byte(provenance)); err != nil {
		t.Fatal(err)
	}
	for _, config := range []string{legacy, strings.ReplaceAll(provenance, testRoutingSubscription, "")} {
		if err := policy.runtimeReady([]byte(config)); err == nil {
			t.Fatal("runtime without required routing r2 emission passed readiness")
		}
	}
}

func TestDeclaredRoutingR3RequiresEvaluationAndProvenanceEmitters(t *testing.T) {
	const r3 = `{"observability":{"level":"standard","routing_journal_format":"r3"}}`
	legacy := strings.Join([]string{
		routingR2Requirement, testCdrSubscription, testRoutingSubscription,
		"        " + routingR2Emitter + `field");`,
	}, "\n")
	emitter := "        " + routingR3Emitter + `field");`
	artifact := routingR3Requirement + "\n" + legacy + "\n" + emitter
	policy, err := observabilityRequirements([]byte(r3), artifact)
	if err != nil || !policy.routingR2 || !policy.routingR3 {
		t.Fatalf("r3 requirements = %+v, %v", policy, err)
	}
	if err := policy.runtimeReady([]byte(artifact)); err != nil {
		t.Fatal(err)
	}
	for _, unsupported := range []string{
		legacy, legacy + "\n" + emitter, routingR3Requirement + "\n" + legacy,
		artifact + "\n" + emitter, strings.ReplaceAll(artifact, routingR2Requirement+"\n", ""),
		strings.ReplaceAll(artifact, testRoutingSubscription+"\n", ""),
	} {
		if _, err := observabilityRequirements([]byte(r3), unsupported); err == nil {
			t.Fatalf("accepted inconsistent r3 artifact: %q", unsupported)
		}
		if err := policy.runtimeReady([]byte(unsupported)); err == nil {
			t.Fatalf("accepted inconsistent r3 runtime: %q", unsupported)
		}
	}
	for _, profile := range []string{
		`{}`, `{"observability":{"level":"standard","routing_journal_format":"r2"}}`,
		`{"observability":{"level":"essential","routing_journal_format":"r3"}}`,
	} {
		if _, err := observabilityRequirements([]byte(profile), artifact); err == nil {
			t.Fatalf("allowed r3 artifact with profile %s", profile)
		}
	}
}
