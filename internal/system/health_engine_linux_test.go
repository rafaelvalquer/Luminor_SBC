package system

import (
	"context"
	"errors"
	"strings"
	"testing"
)

func TestStandardMediaHealthChecksItsOwnUnitAndNGPort(t *testing.T) {
	invocation := strings.Repeat("a", 32)
	running := rc2Snapshot{load: "loaded", active: "active", sub: "running", invocation: invocation}
	for _, tc := range []struct {
		name    string
		unit    rc2Snapshot
		pingErr error
		ping    bool
		status  HealthStatus
		reason  string
	}{
		{name: "pong", unit: running, ping: true, status: HealthHealthy, reason: "ng_pong"},
		{name: "unavailable NG", unit: running, ping: true, pingErr: errors.New("NG timed out"), status: HealthUnavailable, reason: "ng_probe_failed"},
		{name: "stopped", unit: rc2Snapshot{load: "loaded", active: "inactive"}, status: HealthUnavailable, reason: "unit_not_running"},
		{name: "missing invocation", unit: rc2Snapshot{load: "loaded", active: "active", sub: "running"}, status: HealthUnknown, reason: "systemd_invocation_unavailable"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			pinged := false
			got := readStandardMediaHealth(context.Background(), func(_ context.Context, unit string) (rc2Snapshot, error) {
				if unit != StandardMediaUnit {
					t.Fatalf("queried unrelated unit %q", unit)
				}
				return tc.unit, nil
			}, func(_ context.Context, port uint16) error {
				pinged = true
				if port != 2224 {
					t.Fatalf("queried unrelated NG port %d", port)
				}
				return tc.pingErr
			})
			if got.Unit != StandardMediaUnit || got.Functional != tc.status || got.Reason != tc.reason ||
				got.InvocationID != tc.unit.invocation || pinged != tc.ping || got.ObservedAt.IsZero() {
				t.Fatalf("unexpected observation: %+v, NG called = %t", got, pinged)
			}
		})
	}
}

func TestStandardMediaHealthDiscardsPongAcrossInvocationChange(t *testing.T) {
	invocation := strings.Repeat("a", 32)
	calls := 0
	got := readStandardMediaHealth(context.Background(), func(_ context.Context, _ string) (rc2Snapshot, error) {
		calls++
		if calls > 1 {
			invocation = strings.Repeat("b", 32)
		}
		return rc2Snapshot{load: "loaded", active: "active", sub: "running", invocation: invocation}, nil
	}, func(context.Context, uint16) error { return nil })
	if got.Functional != HealthUnknown || got.InvocationID != "" || got.Reason != "systemd_invocation_unconfirmed" {
		t.Fatalf("attributed a pong across Systemd invocations: %+v", got)
	}
}
