package sipoptions

import (
	"maps"
	"testing"
)

func TestParseLocalTrunkProbeReport(t *testing.T) {
	const start = "SIP/2.0 200 OK\r\nCall-ID: local-test\r\n"
	const observation = "X-Luminor-Trunk-Probe: trunk-a up\r\n"
	report, err := parseResponse([]byte(start+observation+"X-Luminor-Trunk-Probe: trunk-b down\r\n\r\n"), "local-test")
	if err != nil || !maps.Equal(report, map[string]string{"trunk-a": "up", "trunk-b": "down"}) {
		t.Fatalf("invalid report: %v, %v", report, err)
	}
	legacy, err := parseResponse([]byte(start+"\r\n"), "local-test")
	if err != nil || len(legacy) != 0 {
		t.Fatalf("legacy readiness should supply no probe observations: %v, %v", legacy, err)
	}
	for _, packet := range []string{
		start + observation + observation + "\r\n",
		start + "X-Luminor-Trunk-Probe: trunk-a registered\r\n\r\n",
		start + "X-Luminor-Trunk-Probe: /another up\r\n\r\n",
		start + observation,
		"SIP/2.0 200 OK\r\nCall-ID: other\r\n" + observation + "\r\n",
	} {
		if _, err := parseResponse([]byte(packet), "local-test"); err == nil {
			t.Fatalf("invalid packet accepted: %q", packet)
		}
	}
}
