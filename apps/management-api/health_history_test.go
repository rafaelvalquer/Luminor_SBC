package main

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestHealthHistoryRetentionFitsAgentResponseLimit(t *testing.T) {
	at := time.Date(2026, 12, 15, 6, 12, 0, 123456789, time.UTC)
	event := system.HealthEvent{Kind: "state_observed", Unit: system.RC2OptimizedUnit, ObservedAt: at,
		PreviousObservedAt: at.Add(-time.Second), Previous: system.HealthUnavailable, Current: system.HealthUnavailable,
		Reason: "health_assessment_changed", Assessment: system.HealthAssessment{State: "unavailable", Phase: "sustained"}}
	events := make([]system.HealthEvent, system.HealthHistoryLimit)
	for i := range events {
		events[i] = event
	}
	snapshot := system.HealthSnapshot{ObservedAt: at, History: events,
		Transcoding: &system.TranscodingHealth{History: events}, Operations: &system.HealthOperations{Node: strings.Repeat("a", 64)}}
	for _, unit := range []string{system.SignalingUnit, system.MediaUnit, system.RC2StandardUnit, system.RC2OptimizedUnit} {
		snapshot.Operations.Availability = append(snapshot.Operations.Availability, system.HealthAvailability{
			Unit: unit, From: at.Add(-time.Hour), Through: at, AvailableMS: 1_000_000, UnavailableMS: 1_000_000, UnknownMS: 1_000_000,
		})
		item := system.HealthComponent{Unit: unit, Process: "running", Functional: system.HealthUnavailable, InvocationID: strings.Repeat("b", 32),
			Reason: "rc2_network_namespace_mismatch", ObservedAt: at, ObservedSince: at.Add(-time.Minute), LastValidAt: at}
		if unit == system.SignalingUnit || unit == system.MediaUnit {
			snapshot.Components = append(snapshot.Components, item)
		} else {
			snapshot.Transcoding.Components = append(snapshot.Transcoding.Components, item)
		}
	}
	for range system.HealthClosedIncidentLimit + 4 {
		incident := system.HealthIncident{ID: strings.Repeat("f", 32), Unit: system.RC2OptimizedUnit,
			Severity: "critical", Status: "resolved", InitialState: "unavailable", FinalState: "healthy",
			StartedAt: at.Add(-time.Minute), LastOccurrenceAt: at.Add(-time.Second), RecoveredAt: at,
			Reason: strings.Repeat("r", 64), LatestEvidence: strings.Repeat("s", 64), IntervalsTruncated: true}
		for range system.HealthIncidentIntervalLimit {
			incident.ObservedIntervals = append(incident.ObservedIntervals, system.HealthIncidentInterval{
				From: at.Add(-time.Minute), Through: at.Add(-time.Second),
			})
		}
		snapshot.Operations.Incidents = append(snapshot.Operations.Incidents, incident)
	}
	body, err := json.Marshal(snapshot)
	if err != nil || len(body) > maxAgentResponse {
		t.Fatalf("retained health snapshot size = %d; accepted limit = %d; encoding error = %v", len(body), maxAgentResponse, err)
	}
}

func TestHealthHistoryProxyPreservesStaleEvidence(t *testing.T) {
	stamp := time.Date(2026, 12, 14, 14, 15, 16, 0, time.UTC)
	snapshot := system.HealthSnapshot{
		ObservedAt: stamp, Stale: true, StorageAvailable: true,
		Components: []system.HealthComponent{
			{Unit: system.SignalingUnit, Process: "unknown", Functional: system.HealthUnknown},
			{Unit: system.MediaUnit, Process: "unknown", Functional: system.HealthUnknown},
		},
		History: []system.HealthEvent{{Kind: "observation_gap", ObservedAt: stamp, Reason: "agent_resumed"}},
		Operations: &system.HealthOperations{
			Node: "fixture-node", ObservedAt: stamp, StorageAvailable: true,
			Incidents: []system.HealthIncident{}, Availability: []system.HealthAvailability{},
		},
	}
	agent := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/v1/health/history" {
			t.Errorf("unexpected agent request: %s %s", r.Method, r.URL.Path)
		}
		_ = json.NewEncoder(w).Encode(snapshot)
	}))
	defer agent.Close()
	client := &http.Client{Transport: &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "tcp", agent.Listener.Addr().String())
	}}}
	defer client.CloseIdleConnections()

	recorder := httptest.NewRecorder()
	healthHistory(client)(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/system/health/history", nil))
	if recorder.Code != http.StatusOK || recorder.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("snapshot response: %d %s", recorder.Code, recorder.Body)
	}
	var observed system.HealthSnapshot
	if err := json.Unmarshal(recorder.Body.Bytes(), &observed); err != nil || !observed.Stale ||
		len(observed.History) != 1 || observed.History[0].Reason != "agent_resumed" ||
		observed.Operations == nil || observed.Operations.Node != "fixture-node" || !observed.Operations.StorageAvailable {
		t.Fatalf("snapshot did not preserve gap: %+v, err = %v", observed, err)
	}
	snapshot.Operations.Node = "invalid/nested"
	recorder = httptest.NewRecorder()
	healthHistory(client)(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/system/health/history", nil))
	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("invalid operational node passed: %d %s", recorder.Code, recorder.Body)
	}

	snapshot.Operations.Node = "fixture-node"
	snapshot.Components[0].Process = "running"
	recorder = httptest.NewRecorder()
	healthHistory(client)(recorder, httptest.NewRequest(http.MethodGet, "/api/v1/system/health/history", nil))
	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("contradictory stale snapshot passed: %d %s", recorder.Code, recorder.Body)
	}
}

func TestHealthSnapshotRejectsUnsupportedHealthyClaims(t *testing.T) {
	snapshot := system.HealthSnapshot{
		Components: []system.HealthComponent{
			{Unit: system.SignalingUnit, Process: "unknown", Functional: system.HealthUnknown},
			{Unit: system.MediaUnit, Process: "unknown", Functional: system.HealthHealthy},
		},
		History: []system.HealthEvent{},
	}
	if validHealthSnapshot(snapshot) {
		t.Fatal("accepted fresh snapshot without observation")
	}
	stamp := time.Now().UTC()
	snapshot.ObservedAt = stamp
	snapshot.Components[1].ObservedAt = stamp
	if validHealthSnapshot(snapshot) {
		t.Fatal("accepted healthy component without running process")
	}
	snapshot.Components[1].Process = "running"
	if !validHealthSnapshot(snapshot) {
		t.Fatal("rejected observed healthy process")
	}
	snapshot.Components[1].Assessment = system.HealthAssessment{State: "healthy", Phase: "confirmed"}
	snapshot.Components[1].Process, snapshot.Components[1].Functional = "stopped", system.HealthUnavailable
	if validHealthSnapshot(snapshot) {
		t.Fatal("accepted a confirmed healthy assessment for a stopped process")
	}
	snapshot.Components[1].Process, snapshot.Components[1].Functional = "running", system.HealthHealthy
	snapshot.Transcoding = &system.TranscodingHealth{
		Components: []system.HealthComponent{
			{Unit: system.RC2StandardUnit, Process: "unknown", Functional: system.HealthUnknown},
			{Unit: system.RC2OptimizedUnit, Process: "running", Functional: system.HealthHealthy, ObservedAt: stamp},
		},
		History: []system.HealthEvent{{Kind: "unit_restarted", Unit: system.RC2OptimizedUnit, ObservedAt: stamp}},
	}
	if !validHealthSnapshot(snapshot) {
		t.Fatal("rejected valid optional RC.2 observations")
	}
	snapshot.Transcoding.History[0].Unit = system.MediaUnit
	if validHealthSnapshot(snapshot) {
		t.Fatal("accepted a base engine event in the RC.2 history")
	}
}
