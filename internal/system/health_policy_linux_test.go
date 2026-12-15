package system

import (
	"encoding/json"
	"testing"
	"time"
)

func TestHealthPolicyUsesBoundedConfiguration(t *testing.T) {
	for _, args := range [][3]string{{"1", "", ""}, {"", "7", ""}, {"3", "2", "-1"}, {"6", "2", "45"}} {
		if _, err := ParseHealthPolicy(args[0], args[1], args[2]); err == nil {
			t.Fatalf("accepted invalid policy: %v", args)
		}
	}
	if _, err := ParseHealthPolicy("4", "3", "60"); err != nil {
		t.Fatal(err)
	}
}

func TestHealthPolicyKeepsCriticalOutageUntilRecovery(t *testing.T) {
	policy, err := ParseHealthPolicy("", "", "")
	if err != nil {
		t.Fatal(err)
	}
	stamp := time.Date(2026, 12, 14, 22, 0, 0, 0, time.UTC)
	state := healthCheckpoint{}
	for _, step := range []struct {
		result     HealthStatus
		process    string
		reason     string
		invocation string
		assessment HealthAssessment
		resumed    bool
	}{
		{HealthHealthy, "running", "ng_pong", "first", HealthAssessment{"healthy", "confirmed"}, false},
		{HealthUnavailable, "running", "ng_probe_failed", "first", HealthAssessment{"degraded", "transient"}, false},
		{HealthUnavailable, "running", "ng_probe_failed", "first", HealthAssessment{"degraded", "transient"}, false},
		{HealthUnavailable, "running", "ng_probe_failed", "first", HealthAssessment{"unavailable", "sustained"}, false},
		{HealthHealthy, "running", "ng_pong", "first", HealthAssessment{"unavailable", "recovering"}, false},
		{HealthUnavailable, "running", "ng_probe_failed", "first", HealthAssessment{"unavailable", "sustained"}, false},
		{HealthUnknown, "unknown", "systemd_query_failed", "", HealthAssessment{"unknown", "unmeasured"}, false},
		{HealthHealthy, "running", "ng_pong", "first", HealthAssessment{"degraded", "recovering"}, true},
		{HealthHealthy, "running", "ng_pong", "first", HealthAssessment{"healthy", "confirmed"}, false},
		{HealthUnavailable, "stopped", "unit_not_running", "", HealthAssessment{"unavailable", "critical_stop"}, false},
		{HealthHealthy, "running", "ng_pong", "second", HealthAssessment{"degraded", "recovering"}, false},
	} {
		stamp = stamp.Add(healthInterval)
		if step.resumed {
			data, err := json.Marshal(state)
			if err != nil {
				t.Fatal(err)
			}
			state = healthCheckpoint{}
			if err := json.Unmarshal(data, &state); err != nil {
				t.Fatal(err)
			}
		}
		check := HealthComponent{Unit: MediaUnit, Process: step.process, Functional: step.result,
			InvocationID: step.invocation, ObservedAt: stamp, Reason: step.reason}
		state, _ = observeHealthWithPolicy(state, stamp, "boot", []HealthComponent{check}, step.resumed, &policy)
		got := state.Components[0]
		if got.Assessment != step.assessment || got.Functional != step.result {
			t.Fatalf("at %s (%s): want raw %s and assessment %+v, got %+v", stamp, step.reason, step.result, step.assessment, got)
		}
	}
	restarted := false
	for _, event := range state.History {
		restarted = restarted || event.Kind == "unit_restarted" && event.Unit == MediaUnit
	}
	if !restarted {
		t.Fatal("hysteresis hid a restart")
	}
}

func TestHealthPolicyExporterWindowAndMissingSamples(t *testing.T) {
	policy, err := ParseHealthPolicy("2", "2", "20")
	if err != nil {
		t.Fatal(err)
	}
	stamp := time.Date(2026, 12, 14, 22, 0, 0, 0, time.UTC)
	state := healthCheckpoint{}
	for _, step := range []struct {
		delay time.Duration
		boot  string
		phase string
	}{
		{0, "first", "transient"},
		{21 * time.Second, "first", "transient"},
		{10 * time.Second, "first", "sustained"},
		{10 * time.Second, "", "transient"},
		{10 * time.Second, "second", "transient"},
	} {
		stamp = stamp.Add(step.delay)
		check := HealthComponent{Unit: SignalingUnit, Process: "running", Functional: HealthUnknown,
			InvocationID: "original", ObservedAt: stamp, Reason: "sip_metrics_probe_failed"}
		state, _ = observeHealthWithPolicy(state, stamp, step.boot, []HealthComponent{check}, false, &policy)
		if got := state.Components[0].Assessment; got.State != "degraded" || got.Phase != step.phase {
			t.Fatalf("at %s: want degraded/%s, got %+v", stamp, step.phase, got)
		}
	}
}

func TestHealthPolicyExpiresCurrentAssessmentWithSnapshot(t *testing.T) {
	stamp := time.Now().UTC()
	assessment := HealthAssessment{"unavailable", "sustained"}
	monitor := &HealthMonitor{}
	monitor.view.Store(&healthView{sampled: true, persisted: true, checkpoint: healthCheckpoint{
		ObservedAt: stamp,
		Components: []savedHealthComponent{{HealthComponent: HealthComponent{
			Unit: MediaUnit, Process: "running", Functional: HealthUnavailable, Assessment: assessment,
		}}},
		History: []HealthEvent{{Kind: "state_observed", Unit: MediaUnit, Current: HealthUnavailable, Assessment: assessment}},
	}})
	snapshot := monitor.Snapshot(stamp.Add(healthMaxAge + time.Second))
	if !snapshot.Stale || snapshot.Components[0].Functional != HealthUnknown ||
		snapshot.Components[0].Assessment != (HealthAssessment{}) || snapshot.History[0].Assessment != assessment {
		t.Fatalf("expired assessment or historical evidence was presented incorrectly: %+v", snapshot)
	}
}
