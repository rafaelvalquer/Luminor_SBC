package main

import (
	"bytes"
	"strings"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestProcessUptime(t *testing.T) {
	for _, tt := range []struct {
		name       string
		properties string
		now        int64
		available  bool
	}{
		{"running", "ExecMainStartTimestampMonotonic=1250000\nMainPID=42\nActiveState=active\n", 3500000, true},
		{"stopped", "MainPID=42\nActiveState=inactive\nExecMainStartTimestampMonotonic=1250000\n", 3500000, false},
		{"no pid", "ActiveState=active\nMainPID=0\nExecMainStartTimestampMonotonic=1250000\n", 3500000, false},
		{"unset start", "ActiveState=active\nMainPID=42\nExecMainStartTimestampMonotonic=0\n", 3500000, false},
		{"malformed start", "ActiveState=active\nMainPID=42\nExecMainStartTimestampMonotonic=unknown\n", 3500000, false},
		{"future start", "ActiveState=active\nMainPID=42\nExecMainStartTimestampMonotonic=3500001\n", 3500000, false},
		{"clock unavailable", "ActiveState=active\nMainPID=42\nExecMainStartTimestampMonotonic=1250000\n", 0, false},
	} {
		t.Run(tt.name, func(t *testing.T) {
			got := processUptime(tt.properties, tt.now)
			if got == nil && !tt.available {
				return
			}
			if got == nil || !tt.available || *got != 2.25 {
				t.Fatalf("unexpected uptime %v", got)
			}
		})
	}
}

func TestObservedHealthForSignalingStatus(t *testing.T) {
	observedAt := time.Date(2026, time.December, 14, 19, 0, 0, 0, time.UTC)
	snapshot := &system.HealthSnapshot{
		ObservedAt: observedAt,
		Components: []system.HealthComponent{
			{Unit: system.SignalingUnit, Process: "running", Functional: system.HealthHealthy, ObservedAt: observedAt},
			{Unit: system.MediaUnit, Process: "running", Functional: system.HealthUnavailable, ObservedAt: observedAt},
		},
	}
	var out bytes.Buffer
	renderObservedHealth(&out, snapshot, system.SignalingUnit)
	if got := out.String(); !strings.Contains(got, "OpenSIPS") || !strings.Contains(got, "healthy") ||
		!strings.Contains(got, observedAt.Format(time.RFC3339)) || strings.Contains(got, "RTPengine") {
		t.Fatalf("unexpected signaling health view: %q", got)
	}
	snapshot.Stale = true
	out.Reset()
	renderObservedHealth(&out, snapshot, system.SignalingUnit)
	if got := out.String(); !strings.Contains(got, "Unknown") || strings.Contains(got, "healthy") {
		t.Fatalf("unexpected stale view: %q", got)
	}
}
