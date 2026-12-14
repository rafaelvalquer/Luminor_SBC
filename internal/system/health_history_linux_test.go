package system

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func testEngineHealth(at time.Time, invocation string) []HealthComponent {
	return []HealthComponent{
		{Unit: SignalingUnit, ObservedAt: at, Process: "running", Functional: HealthUnknown,
			Reason: "functional_probe_unavailable", InvocationID: invocation},
		{Unit: MediaUnit, ObservedAt: at, Process: "running", Functional: HealthHealthy,
			Reason: "ng_pong", InvocationID: "abcd"},
	}
}

func TestHealthCheckpointDetectsRestartBetweenAgentProcesses(t *testing.T) {
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	first, err := OpenHealthMonitor(directory)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { first.Close() })
	if simultaneous, err := OpenHealthMonitor(directory); err == nil {
		simultaneous.Close()
		t.Fatal("a second collector opened the same checkpoint")
	}
	observed := time.Date(2026, 12, 14, 20, 0, 0, 0, time.UTC)
	initial, changed := observeHealth(first.view.Load().checkpoint, observed, "boot", testEngineHealth(observed, "old"), false)
	if !changed || len(initial.History) != 2 {
		t.Fatalf("first observation: %+v", initial.History)
	}
	if err := first.save(initial); err != nil {
		t.Fatal(err)
	}
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}

	reopened, err := OpenHealthMonitor(directory)
	if err != nil {
		t.Fatal(err)
	}
	defer reopened.Close()
	after := observed.Add(15 * time.Second)
	stale := reopened.Snapshot(after)
	if !stale.Stale || stale.Components[1].Functional != HealthUnknown ||
		!stale.Components[1].LastValidAt.Equal(observed) {
		t.Fatalf("checkpoint presented as fresh after restarting: %+v", stale)
	}
	fresh, changed := observeHealth(reopened.view.Load().checkpoint, after, "boot", testEngineHealth(after, "new"), true)
	if !changed || len(fresh.History) != 4 {
		t.Fatalf("resumption history: %+v", fresh.History)
	}
	gap, restart := fresh.History[2], fresh.History[3]
	if gap.Kind != "observation_gap" || gap.Reason != "agent_resumed" || restart.Kind != "unit_restarted" ||
		restart.Unit != SignalingUnit || !restart.PreviousObservedAt.Equal(observed) || !restart.ObservedAt.Equal(after) {
		t.Fatalf("unexpected gap or restart: %+v / %+v", gap, restart)
	}
	if err := reopened.save(fresh); err != nil {
		t.Fatal(err)
	}
	disk, err := loadHealthCheckpoint(reopened.root)
	if err != nil || disk.Components[0].LastInvocation != "new" {
		t.Fatalf("checkpoint did not advance: %+v, %v", disk, err)
	}
	reopened.view.Store(&healthView{checkpoint: disk, sampled: true, persisted: true})
	view := reopened.Snapshot(after)
	if view.Stale || view.Components[0].Process != "running" || view.Components[0].Functional != HealthUnknown ||
		view.Components[1].Functional != HealthHealthy {
		t.Fatalf("conflated process and functional states: %+v", view)
	}
	if !reopened.Snapshot(after.Add(healthMaxAge + time.Second)).Stale {
		t.Fatal("old measurement did not expire")
	}
}

func TestHealthHistoryPreservesUnknownGapsAndBounds(t *testing.T) {
	at := time.Date(2026, 12, 14, 20, 0, 0, 0, time.UTC)
	current, _ := observeHealth(healthCheckpoint{}, at, "boot", testEngineHealth(at, "original"), false)
	for i := 1; i <= healthHistoryLimit+2; i++ {
		at = at.Add(time.Second)
		checks := testEngineHealth(at, "original")
		if i%2 == 0 {
			checks[1].Functional, checks[1].Reason = HealthUnavailable, "ng_probe_failed"
		}
		current, _ = observeHealth(current, at, "boot", checks, false)
	}
	if !current.HistoryTruncated || len(current.History) != healthHistoryLimit {
		t.Fatalf("history not bounded: %d", len(current.History))
	}

	at = at.Add(2*healthInterval + time.Second)
	checks := testEngineHealth(at, "")
	checks[0].Process, checks[0].Reason = "unknown", "systemd_query_failed"
	current, _ = observeHealth(current, at, "boot", checks, false)
	gap := current.History[len(current.History)-3]
	if gap.Kind != "observation_gap" || gap.Reason != "sampling_gap" || current.Components[0].LastInvocation != "original" {
		t.Fatalf("missing observation gap or last known identity: %+v / %+v", gap, current.Components[0])
	}
	at = at.Add(time.Second)
	current, _ = observeHealth(current, at, "second-boot", testEngineHealth(at, "different"), false)
	if current.History[len(current.History)-2].Kind != "node_restarted" ||
		current.History[len(current.History)-1].Kind != "state_observed" {
		t.Fatalf("node restart not distinct from unit restart: %+v", current.History[len(current.History)-3:])
	}
}

func TestHealthMonitorIsolatesUnreadableRC2Checkpoint(t *testing.T) {
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(directory, rc2CheckpointName)
	invalid := []byte(`{"version":1,"components":[]}`)
	if err := os.WriteFile(path, invalid, 0600); err != nil {
		t.Fatal(err)
	}
	monitor, err := OpenHealthMonitor(directory)
	if err != nil {
		t.Fatal(err)
	}
	defer monitor.Close()
	if monitor.rc2StoreWritable || !monitor.Snapshot(time.Now()).StorageAvailable {
		t.Fatal("damaged optional RC.2 state must not disable the base health checkpoint")
	}
	at := time.Now().UTC()
	base, _ := observeHealth(healthCheckpoint{}, at, "boot", testEngineHealth(at, "original"), false)
	if err := monitor.save(base); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(path)
	if err != nil || string(data) != string(invalid) {
		t.Fatalf("damaged RC.2 evidence was not preserved: %q, %v", data, err)
	}
}

func TestHealthCheckpointRejectsSymbolicLink(t *testing.T) {
	directory := t.TempDir()
	if err := os.Chmod(directory, 0700); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(t.TempDir(), "untrusted")
	if err := os.WriteFile(target, []byte("{}"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, filepath.Join(directory, healthCheckpointName)); err != nil {
		t.Fatal(err)
	}
	if monitor, err := OpenHealthMonitor(directory); err == nil {
		monitor.Close()
		t.Fatal("symbolic checkpoint accepted")
	}
}

func TestHealthRestartSurvivesMissingBootObservation(t *testing.T) {
	started := time.Date(2026, 12, 14, 20, 0, 0, 0, time.UTC)
	for _, scenario := range []struct {
		name, recoveredBoot, event, reason string
	}{
		{"same boot", "boot-a", "unit_restarted", "systemd_invocation_changed"},
		{"new boot", "boot-b", "node_restarted", "linux_boot_id_changed"},
	} {
		t.Run(scenario.name, func(t *testing.T) {
			path := t.TempDir()
			if err := os.Chmod(path, 0700); err != nil {
				t.Fatal(err)
			}
			monitor, err := OpenHealthMonitor(path)
			if err != nil {
				t.Fatal(err)
			}
			defer monitor.Close()

			initial, _ := observeHealth(healthCheckpoint{}, started, "boot-a", testEngineHealth(started, "first"), false)
			missingAt := started.Add(healthInterval)
			missing, changed := observeHealth(initial, missingAt, "", testEngineHealth(missingAt, "unattributed"), false)
			if changed || missing.BootID != "" || missing.LastKnownBootID != "boot-a" ||
				missing.Components[0].LastInvocation != "first" || !missing.LastKnownBootAt.Equal(started) {
				t.Fatalf("unattributed observation altered known boot or invocation: %+v", missing)
			}
			if err := monitor.save(missing); err != nil {
				t.Fatal(err)
			}
			loaded, err := loadHealthCheckpoint(monitor.root)
			if err != nil {
				t.Fatal(err)
			}
			monitor.view.Store(&healthView{checkpoint: loaded, sampled: true, persisted: true})
			if reported := monitor.Snapshot(missingAt); reported.BootID != "" {
				t.Fatalf("last known boot was reported as current: %+v", reported)
			}
			recoveredAt := missingAt.Add(healthInterval)
			recovered, changed := observeHealth(loaded, recoveredAt, scenario.recoveredBoot,
				testEngineHealth(recoveredAt, "second"), false)
			if !changed || len(recovered.History) != len(initial.History)+1 {
				t.Fatalf("missing or duplicate restart: %+v", recovered.History)
			}
			event := recovered.History[len(recovered.History)-1]
			if event.Kind != scenario.event || event.Reason != scenario.reason ||
				!event.PreviousObservedAt.Equal(started) || !event.ObservedAt.Equal(recoveredAt) {
				t.Fatalf("wrong restart evidence after unavailable boot: %+v", event)
			}
		})
	}
}
