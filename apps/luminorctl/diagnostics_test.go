package main

import "testing"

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
