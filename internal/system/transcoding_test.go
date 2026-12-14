package system

import (
	"context"
	"errors"
	"fmt"
	"testing"
)

func TestTranscodingSnapshotRejectsOldStartup(t *testing.T) {
	instance := rc2Instances[1]
	invocation := "1234567890abcdef1234567890abcdef"
	namespace := "net:[1]"
	state := rc2Snapshot{
		load: "loaded", active: "active", sub: "running", mainPID: "42", invocation: invocation,
		statusText: fmt.Sprintf(`{"instance":"optimized","pid":42,"ng_port":22231,"path":"/opt/luminor/transcoding-engine/1.0.0-rc.2/optimized/lib/libbcg729.so.0","sha256":"%s","version":"1.0.0-rc.2","invocation_id":"%s","network_namespace":"%s"}`,
			instance.digest, invocation, namespace),
	}
	for _, test := range []struct {
		name, want  string
		first, last rc2Snapshot
		pingError   error
		verified    bool
		namespace   string
	}{
		{"ready", "ready", state, state, nil, true, namespace},
		{"wrong namespace", "network_namespace_mismatch", state, state, nil, false, "net:[2]"},
		{"stopped", "not_running", rc2Snapshot{load: "loaded", active: "inactive"}, rc2Snapshot{}, nil, false, namespace},
		{"optional", "not_installed", rc2Snapshot{load: "not-found", active: "inactive"}, rc2Snapshot{}, nil, false, namespace},
		{"old", "startup_unverified", rc2Snapshot{
			load: "loaded", active: "active", sub: "running", mainPID: "43",
			invocation: "abcdef1234567890abcdef1234567890", statusText: state.statusText,
		}, rc2Snapshot{}, nil, false, namespace},
		{"restart during ping", "state_changed", state, rc2Snapshot{mainPID: "43"}, nil, false, namespace},
		{"NG failed", "ng_unavailable", state, state, errors.New("timeout"), true, namespace},
	} {
		t.Run(test.name, func(t *testing.T) {
			reads, pings := 0, 0
			read := func(_ context.Context, name string) (rc2Snapshot, error) {
				if name != "luminor-sbc-media-rc2@optimized.service" {
					t.Errorf("unexpected query for %s", name)
				}
				reads++
				if reads == 1 {
					return test.first, nil
				}
				return test.last, nil
			}
			report := inspectRC2(t.Context(), instance, test.namespace, read, func(_ context.Context, port uint16) error {
				if port != instance.port {
					t.Errorf("unexpected ping to port %d", port)
				}
				pings++
				return test.pingError
			})
			if report.Status != test.want || report.StartupVerified != test.verified ||
				report.StartupVerified != (report.LibrarySHA256 == instance.digest) {
				t.Fatalf("unexpected report: %+v", report)
			}
			if (test.verified || test.want == "state_changed") != (pings == 1 && reads == 2) {
				t.Fatalf("unexpected readiness checks: %d reads, %d pings", reads, pings)
			}
		})
	}

	unavailable := errors.New("systemd query failed")
	reads := 0
	report := inspectRC2(t.Context(), instance, namespace, func(context.Context, string) (rc2Snapshot, error) {
		reads++
		if reads == 1 {
			return state, nil
		}
		return rc2Snapshot{}, unavailable
	}, func(context.Context, uint16) error { return nil })
	if reads != 2 || report.Status != "status_unavailable" || report.StartupVerified || report.running || report.invocation != "" {
		t.Fatalf("failed recheck must not claim a restart or verified health: %+v", report)
	}
}
