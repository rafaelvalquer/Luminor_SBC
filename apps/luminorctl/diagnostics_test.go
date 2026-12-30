package main

import (
	"testing"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestDoctorRC2OperationalScope(t *testing.T) {
	for _, tc := range []struct {
		name       string
		process    string
		functional system.HealthStatus
		reason     string
		want       string
	}{
		{"out of scope", "unknown", system.HealthUnknown, "rc2_not_configured", "SKIPPED"},
		{"configuration inaccessible", "unknown", system.HealthUnknown, "rc2_configuration_unavailable", "UNKNOWN"},
		{"configured instance stopped", "stopped", system.HealthUnavailable, "rc2_not_running", "FAIL"},
		{"ready", "running", system.HealthHealthy, "rc2_ready", "PASS"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			item := system.HealthComponent{
				Unit: system.RC2OptimizedUnit, Process: tc.process, Functional: tc.functional, Reason: tc.reason,
			}
			got, _, _ := functionalObservation(item)
			if got != tc.want {
				t.Fatalf("functional observation returned %s, want %s", got, tc.want)
			}
		})
	}
}

func TestPostgreSQLDiagnosticChecksManagedCluster(t *testing.T) {
	const managedCluster = "postgresql@17-main.service"
	var found int
	for _, target := range services {
		if target.name != "PostgreSQL" {
			continue
		}
		found++
		if target.unit != managedCluster || target.optional {
			t.Fatalf("PostgreSQL diagnostic must require %s, got %+v", managedCluster, target)
		}
	}
	if found != 1 {
		t.Fatalf("expected one managed PostgreSQL diagnostic, got %d", found)
	}
	if unit := journalUnits["postgresql"]; unit != managedCluster {
		t.Fatalf("PostgreSQL journal must query %s, got %q", managedCluster, unit)
	}
}
