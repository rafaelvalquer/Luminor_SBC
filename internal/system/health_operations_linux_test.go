package system

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestOperationalCheckpointSurvivesBaseRewriteAndNodeMismatch(t *testing.T) {
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	monitor, err := OpenHealthMonitor(directory)
	if err != nil {
		t.Fatal(err)
	}
	defer monitor.Close()
	if err := monitor.EnableOperations("node-a"); err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	ledger := monitor.view.Load().operations
	ledger.ObservedAt = now
	check := HealthComponent{Unit: SignalingUnit, ObservedAt: now, Process: "running", Functional: HealthUnknown,
		Reason: "sip_metrics_probe_failed", Assessment: HealthAssessment{"degraded", "sustained"}}
	ledger.observeComponent(check, "boot", false)
	if err := monitor.saveSeries(ledger, opsStageName, opsCheckpointName); err != nil {
		t.Fatal(err)
	}
	checkpoint, _ := observeHealth(healthCheckpoint{}, now, "boot", testEngineHealth(now, "current"), false)
	if err := monitor.save(checkpoint); err != nil {
		t.Fatal(err)
	}
	if err := monitor.EnableOperations("node-b"); err == nil || monitor.opsStoreWritable {
		t.Fatal("accepted a checkpoint belonging to another node")
	}
	if got := monitor.Snapshot(now).Operations; got.StorageAvailable || got.Node != "node-b" || len(got.Incidents) != 0 {
		t.Fatalf("exposed incidents from another node: %+v", got)
	}
	if err := monitor.EnableOperations("node-a"); err != nil {
		t.Fatal(err)
	}
	if got := monitor.Snapshot(now).Operations; !got.StorageAvailable || len(got.Incidents) != 1 || got.Incidents[0].Severity != "warning" {
		t.Fatalf("base rewrite did not preserve the warning: %+v", got)
	}
	if _, err := os.Stat(filepath.Join(directory, opsCheckpointName)); err != nil {
		t.Fatal(err)
	}
}

func TestOperationalIncidentCoverageExcludesGap(t *testing.T) {
	start := time.Date(2026, 12, 15, 1, 0, 0, 0, time.UTC)
	state := operationsCheckpoint{Version: 1, Node: "test-node"}
	var id string
	for _, step := range []struct {
		second int
		raw    HealthStatus
		phase  HealthAssessment
		gap    bool
	}{
		{0, HealthHealthy, HealthAssessment{"healthy", "confirmed"}, false},
		{10, HealthHealthy, HealthAssessment{"healthy", "confirmed"}, false},
		{20, HealthUnavailable, HealthAssessment{"degraded", "transient"}, false},
		{30, HealthUnavailable, HealthAssessment{"unavailable", "sustained"}, false},
		{40, HealthUnavailable, HealthAssessment{"unavailable", "sustained"}, false},
		{90, HealthUnavailable, HealthAssessment{"unavailable", "sustained"}, true},
		{100, HealthHealthy, HealthAssessment{"unavailable", "recovering"}, false},
		{110, HealthHealthy, HealthAssessment{"healthy", "confirmed"}, false},
	} {
		at := start.Add(time.Duration(step.second) * time.Second)
		sample := HealthComponent{Unit: MediaUnit, Functional: step.raw, Process: "running", InvocationID: "same",
			ObservedAt: at, Reason: "ng_pong", Assessment: step.phase}
		if step.raw == HealthUnavailable {
			sample.Reason = "ng_probe_failed"
		}
		state, _ = advanceOperations(state, at, "boot", []savedHealthComponent{{HealthComponent: sample}}, nil, step.gap)
		if !validOperationsCheckpoint(state, "test-node") {
			t.Fatalf("invalid operational checkpoint at %d: %+v", step.second, state)
		}
		if step.second < 30 && len(state.Incidents) != 0 {
			t.Fatal("transient failure opened an incident")
		}
		if step.second == 30 {
			id = state.Incidents[0].ID
		}
	}
	got := state.snapshot(true)
	incident, coverage := got.Incidents[0], got.Availability[0]
	if len(got.Incidents) != 1 || incident.ID != id || incident.Status != "resolved" || incident.Severity != "critical" ||
		!incident.LastOccurrenceAt.Equal(start.Add(90*time.Second)) || !incident.RecoveredAt.Equal(start.Add(110*time.Second)) ||
		incident.ObservedMS != 10_000 || coverage.AvailableMS != 20_000 || coverage.UnavailableMS != 20_000 || coverage.UnknownMS != 70_000 {
		t.Fatalf("incorrect evidence: %+v; coverage: %+v", incident, coverage)
	}
	if len(incident.ObservedIntervals) != 1 || !incident.ObservedIntervals[0].From.Equal(start.Add(30*time.Second)) ||
		!incident.ObservedIntervals[0].Through.Equal(start.Add(40*time.Second)) {
		t.Fatalf("incident interval included an observation gap: %+v", incident.ObservedIntervals)
	}
	got.Incidents[0].RecoveredAt = coverage.Through.Add(time.Second)
	got.ObservedAt = got.ObservedAt.Add(2 * time.Second)
	if got.Valid() {
		t.Fatal("accepted recovery beyond the unit's observation coverage")
	}
}

func TestOperationalHealthDoesNotBridgeClockRollback(t *testing.T) {
	stamp := time.Date(2026, 12, 15, 1, 0, 0, 0, time.UTC)
	state := operationsCheckpoint{Version: 1, Node: "test-node"}
	check := HealthComponent{Unit: MediaUnit, Process: "running", InvocationID: "same", ObservedAt: stamp, Functional: HealthHealthy}
	state.observeComponent(check, "boot", false)
	check.ObservedAt, check.Functional = stamp.Add(-time.Second), HealthUnavailable
	if !state.observeComponent(check, "boot", false) || state.observeComponent(check, "boot", false) {
		t.Fatal("only the first backward sample should invalidate persisted continuity")
	}
	check.ObservedAt, check.Functional = stamp.Add(5*time.Second), HealthHealthy
	state.observeComponent(check, "boot", false)
	if got := state.Series[0]; got.AvailableMS != 0 || got.UnavailableMS != 0 || got.UnknownMS != 5_000 {
		t.Fatalf("classified coverage across a clock rollback: %+v", got)
	}
}

func TestOperationalHealthRetainsLateRecoveryAndResumesPending(t *testing.T) {
	start := time.Date(2026, 12, 15, 1, 0, 0, 0, time.UTC)
	state := operationsCheckpoint{Version: 1, Node: "test-node",
		Incidents: []HealthIncident{{ID: "late", Unit: MediaUnit, Status: "open", StartedAt: start}}}
	for index := range HealthClosedIncidentLimit {
		state.Incidents = append(state.Incidents, HealthIncident{ID: "earlier", Status: "resolved",
			RecoveredAt: start.Add(time.Duration(index) * time.Second)})
	}
	policy, err := ParseHealthPolicy("", "", "")
	if err != nil {
		t.Fatal(err)
	}
	at := start.Add(time.Minute)
	raw := HealthComponent{Unit: MediaUnit, Functional: HealthHealthy, Process: "running",
		Reason: "ng_pong", ObservedAt: at}
	previous := resumeIncidentRecovery(healthCheckpoint{}, []HealthComponent{raw}, state.Incidents)
	first, _ := observeHealthWithPolicy(previous, at, "boot", []HealthComponent{raw}, false, &policy)
	state, _ = advanceOperations(state, at, "boot", first.Components, nil, true)
	if state.Incidents[0].Status != "open" || first.Components[0].Assessment.Phase != "recovering" {
		t.Fatal("first success after rollback resolved an open incident")
	}
	raw.ObservedAt = at.Add(10 * time.Second)
	second, _ := observeHealthWithPolicy(first, raw.ObservedAt, "boot", []HealthComponent{raw}, false, &policy)
	state, _ = advanceOperations(state, raw.ObservedAt, "boot", second.Components, nil, false)
	if !state.Truncated || len(state.Incidents) != HealthClosedIncidentLimit ||
		state.Incidents[0].ID != "late" || state.Incidents[0].Status != "resolved" {
		t.Fatal("late recovery was dropped by retention")
	}
}

func TestOperationalRC2DismissalPreservesEvidenceAndReoptIn(t *testing.T) {
	start := time.Date(2026, 12, 30, 13, 0, 0, 0, time.UTC)
	before := operationsCheckpoint{Version: 2, Node: "test-node"}
	failure := HealthComponent{Unit: RC2StandardUnit, Process: "stopped", Functional: HealthUnavailable,
		Reason: "rc2_not_running", Assessment: HealthAssessment{"unavailable", "critical_stop"}, ObservedAt: start}
	sample := func(state operationsCheckpoint, raw HealthComponent) operationsCheckpoint {
		next, _ := advanceOperations(state, raw.ObservedAt, "boot", nil, []savedHealthComponent{{HealthComponent: raw}}, false)
		if !validOperationsCheckpoint(next, "test-node") {
			t.Fatalf("invalid checkpoint: %+v", next)
		}
		return next
	}
	before = sample(before, failure)
	failure.ObservedAt = start.Add(time.Second)
	before = sample(before, failure)
	legacy := before.Incidents[0]
	disabled := HealthComponent{Unit: RC2StandardUnit, Process: "unknown", Functional: HealthUnknown,
		Reason: rc2NotConfigured, Assessment: HealthAssessment{"unknown", "unmeasured"}, ObservedAt: start.Add(2 * time.Second)}
	other := disabled
	other.Unit = RC2OptimizedUnit
	before = sample(before, other)
	if len(before.Incidents) != 1 || before.Incidents[0].Status != "open" {
		t.Fatal("optional instance changed a different instance's incident")
	}
	dismissed := sample(before, disabled)
	got := dismissed.Incidents[0]
	if got.Status != "dismissed" || got.FinalState != "unknown" || !got.RecoveredAt.IsZero() ||
		!got.DismissedAt.Equal(disabled.ObservedAt) || got.ID != legacy.ID || got.ObservedMS != legacy.ObservedMS ||
		!got.LastOccurrenceAt.Equal(legacy.LastOccurrenceAt) || before.Incidents[0].Status != "open" {
		t.Fatalf("dismissal changed prior observations or claimed recovery: %+v", got)
	}
	disabled.ObservedAt = start.Add(3 * time.Second)
	dismissed = sample(dismissed, disabled)
	coverage := dismissed.Series[0]
	if len(dismissed.Incidents) != 1 || coverage.AvailableMS != 0 || coverage.UnavailableMS != 1000 || coverage.UnknownMS != 2000 {
		t.Fatalf("disabled interval misclassified: %+v", coverage)
	}
	failure.ObservedAt = start.Add(4 * time.Second)
	reconfigured := sample(dismissed, failure)
	if len(reconfigured.Incidents) != 2 || reconfigured.Incidents[1].ID == got.ID ||
		reconfigured.Incidents[1].Status != "open" {
		t.Fatal("new failure was suppressed after reconfiguration")
	}
}

func TestOperationsUpgradePreservesRollbackCheckpoint(t *testing.T) {
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	monitor, err := OpenHealthMonitor(directory)
	if err != nil {
		t.Fatal(err)
	}
	defer monitor.Close()
	at := time.Now().UTC()
	legacy := operationsCheckpoint{Version: 1, Node: "node-a", ObservedAt: at}
	legacy.observeComponent(HealthComponent{Unit: RC2StandardUnit, Process: "stopped",
		Functional: HealthUnavailable, Reason: "rc2_not_running", ObservedAt: at,
		Assessment: HealthAssessment{"unavailable", "critical_stop"}}, "boot", false)
	if err := monitor.saveSeries(legacy, opsStageName, legacyOpsCheckpointName); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(directory, legacyOpsCheckpointName)
	original, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := monitor.EnableOperations("node-a"); err != nil {
		t.Fatal(err)
	}
	migrated := monitor.view.Load().operations
	if migrated.Version != 2 || migrated.Incidents[0].ID != legacy.Incidents[0].ID {
		t.Fatal("legacy incident was not imported into v2")
	}
	now := at.Add(time.Second)
	disabled := HealthComponent{Unit: RC2StandardUnit, Process: "unknown", Functional: HealthUnknown,
		Reason: rc2NotConfigured, ObservedAt: now, Assessment: HealthAssessment{"unknown", "unmeasured"}}
	migrated, _ = advanceOperations(migrated, now, "boot", nil, []savedHealthComponent{{HealthComponent: disabled}}, false)
	if err := monitor.saveSeries(migrated, opsStageName, opsCheckpointName); err != nil {
		t.Fatal(err)
	}
	if err := monitor.EnableOperations("node-a"); err != nil {
		t.Fatal(err)
	}
	if monitor.view.Load().operations.Incidents[0].Status != "dismissed" {
		t.Fatal("reloading the v2 checkpoint resurrected the original incident")
	}
	after, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(original, after) {
		t.Fatal("the v1 checkpoint changed during the upgrade")
	}
	if err := os.WriteFile(filepath.Join(directory, opsCheckpointName), []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := monitor.EnableOperations("node-a"); err == nil || monitor.opsStoreWritable {
		t.Fatal("invalid v2 was silently replaced with legacy state")
	}
}
