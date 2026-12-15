package main

import (
	"encoding/json"
	"slices"
	"testing"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func TestCallIncidentsRespectNodeComponentAndPhaseBoundaries(t *testing.T) {
	at := func(second int64) time.Time { return time.Unix(1_800_000_000+second, 0).UTC() }
	micro := func(second int64) *int64 {
		value := at(second).UnixMicro()
		return &value
	}
	windows := observedCallIncidentWindows(callIntelligenceOverview{StartedUS: micro(10), AnsweredUS: micro(20), EndedUS: micro(40)})
	incident := func(id, unit string, start, end int64) system.HealthIncident {
		return system.HealthIncident{ID: id, Unit: unit, StartedAt: at(start), LastOccurrenceAt: at(end)}
	}
	ops := &system.HealthOperations{Node: "node-a", StorageAvailable: true,
		Availability: []system.HealthAvailability{
			{Unit: system.SignalingUnit, From: at(5), Through: at(50)},
			{Unit: system.MediaUnit, From: at(5), Through: at(50)},
		},
		Incidents: []system.HealthIncident{
			incident("expired", system.SignalingUnit, 0, 9),
			incident("initial", system.SignalingUnit, 10, 19),
			incident("answer", system.SignalingUnit, 20, 20),
			incident("end", system.SignalingUnit, 40, 40),
			incident("before-media", system.MediaUnit, 10, 19),
			incident("actual-media-window", system.MediaUnit, 30, 42),
			incident("unknown-variant", system.RC2OptimizedUnit, 10, 45),
		}}
	ops.Incidents[1].ObservedIntervals = []system.HealthIncidentInterval{{From: at(11), Through: at(15)}}
	ops.Incidents[5].ObservedIntervals = []system.HealthIncidentInterval{
		{From: at(30), Through: at(34)}, {From: at(34), Through: at(42)},
	}
	other := correlateCallIncidents("node-b", windows, ops)
	if other.Status != "no_health_coverage" || len(other.Matches) != 0 {
		t.Fatalf("reported evidence from another node: %+v", other)
	}
	got := correlateCallIncidents("node-a", windows, ops)
	if got.Status != "available" || got.Partial || len(got.Matches) != 5 {
		t.Fatalf("incorrect correlation: %+v", got)
	}
	want := map[string][]string{"initial": {"setup"}, "answer": {"media"}, "end": {"termination"},
		"before-media": {"setup"}, "actual-media-window": {"media", "termination"}}
	wantPoints := map[string][]int64{
		"initial":             {at(10).UnixMicro(), at(11).UnixMicro(), at(15).UnixMicro(), at(19).UnixMicro()},
		"answer":              {at(20).UnixMicro()},
		"end":                 {at(40).UnixMicro()},
		"before-media":        {at(10).UnixMicro(), at(19).UnixMicro()},
		"actual-media-window": {at(30).UnixMicro(), at(34).UnixMicro()},
	}
	for _, match := range got.Matches {
		if !slices.Equal(match.ObservedPointsUS, wantPoints[match.Incident.ID]) {
			t.Fatalf("unexpected points for %s: %v", match.Incident.ID, match.ObservedPointsUS)
		}
		if !slices.Equal(match.Phases, want[match.Incident.ID]) {
			t.Fatalf("unexpected phases for %s: %v", match.Incident.ID, match.Phases)
		}
		wantBasis := "cdr_signaling"
		if match.Incident.Unit == system.MediaUnit {
			wantBasis = "node_media_window"
		}
		if match.ComponentBasis != wantBasis {
			t.Fatalf("incorrect evidence basis: %+v", match)
		}
		delete(want, match.Incident.ID)
	}
}

func TestCallIncidentMatchRequiresObservedEvidenceInsidePhase(t *testing.T) {
	at := func(second int64) time.Time { return time.Unix(1_800_000_000+second, 0).UTC() }
	windows := []callIncidentWindow{{phase: "media", start: at(20), end: at(30), media: true}}
	ops := &system.HealthOperations{Node: "node-a", StorageAvailable: true,
		Availability: []system.HealthAvailability{
			{Unit: system.SignalingUnit, From: at(0), Through: at(60)},
			{Unit: system.MediaUnit, From: at(0), Through: at(60), UnknownMS: 20_000},
		},
		Incidents: []system.HealthIncident{{
			Unit: system.MediaUnit, StartedAt: at(10), LastOccurrenceAt: at(50), ObservedMS: 20_000,
			ObservedIntervals: []system.HealthIncidentInterval{{From: at(10), Through: at(19)}, {From: at(39), Through: at(50)}},
		}}}
	gap := correlateCallIncidents("node-a", windows, ops)
	if len(gap.Matches) != 0 || !gap.Partial {
		t.Fatalf("interpolated evidence through the gap: %+v", gap)
	}
	ops.Incidents[0].ObservedIntervals[0].Through = at(21)
	got := correlateCallIncidents("node-a", windows, ops)
	if len(got.Matches) != 1 || !slices.Equal(got.Matches[0].Phases, []string{"media"}) {
		t.Fatalf("missed the retained evidence: %+v", got)
	}
	if !slices.Equal(got.Matches[0].ObservedPointsUS, []int64{at(21).UnixMicro()}) {
		t.Fatalf("included a point outside the phase: %+v", got.Matches[0])
	}
	ops.Incidents[0].ObservedIntervals = []system.HealthIncidentInterval{{From: at(19), Through: at(31)}}
	intervalOnly := correlateCallIncidents("node-a", windows, ops)
	if len(intervalOnly.Matches) != 1 || !slices.Equal(intervalOnly.Matches[0].Phases, []string{"media"}) {
		t.Fatalf("lost the interval-only coincidence: %+v", intervalOnly)
	}
	points, err := json.Marshal(intervalOnly.Matches[0].ObservedPointsUS)
	if err != nil || string(points) != "[]" {
		t.Fatalf("fabricated a point or returned a null array: %s (%v)", points, err)
	}
	ops.Incidents[0].ObservedIntervals = nil
	legacy := correlateCallIncidents("node-a", windows, ops)
	if len(legacy.Matches) != 0 || !legacy.Partial {
		t.Fatalf("substituted the legacy incident envelope for evidence: %+v", legacy)
	}
}

func TestCallIncidentWindowsDoNotBridgeLostObservations(t *testing.T) {
	at := func(second int64) time.Time { return time.Unix(1_800_000_000+second, 0).UTC() }
	micro := func(second int64) *int64 {
		value := at(second).UnixMicro()
		return &value
	}
	al := observedCallIncidentWindows(callIntelligenceOverview{
		StartedUS: micro(10), ProgressedUS: micro(12), AnsweredUS: micro(20), EndedUS: micro(40), ObservationLostUS: micro(15),
	})
	if len(al) != 3 || !al[0].overlaps(at(12), at(12)) || al[0].overlaps(at(13), at(19)) {
		t.Fatalf("bridged an unobserved setup: %+v", al)
	}
	active := observedCallIncidentWindows(callIntelligenceOverview{StartedUS: micro(10), AnsweredUS: micro(20)})
	if len(active) != 2 || !active[1].overlaps(at(20), at(20)) || active[1].overlaps(at(30), at(40)) {
		t.Fatalf("extended an active call past the last marker: %+v", active)
	}
	mediaGap := observedCallIncidentWindows(callIntelligenceOverview{
		StartedUS: micro(10), AnsweredUS: micro(20), EndedUS: micro(40), ObservationLostUS: micro(25),
	})
	if len(mediaGap) != 3 || mediaGap[1].overlaps(at(21), at(39)) || mediaGap[2].media == false {
		t.Fatalf("bad handling of media observation gap and known ending: %+v", mediaGap)
	}
	if !incompleteCallIncidentEvidence(callIntelligenceOverview{StartedUS: micro(20), AnsweredUS: micro(10), EndedUS: micro(40)}) {
		t.Fatal("out-of-order milestones were not marked as partial")
	}
	failed := observedCallIncidentWindows(callIntelligenceOverview{StartedUS: micro(10), EndedUS: micro(20)})
	matches := correlateCallIncidents("node-a", failed, &system.HealthOperations{Node: "node-a", StorageAvailable: true,
		Availability: []system.HealthAvailability{{Unit: system.MediaUnit, From: at(9), Through: at(21)}},
		Incidents:    []system.HealthIncident{{Unit: system.MediaUnit, StartedAt: at(12), LastOccurrenceAt: at(19)}},
	})
	if len(matches.Matches) != 1 || !slices.Equal(matches.Matches[0].Phases, []string{"setup"}) {
		t.Fatalf("missed RTPengine candidate before a failed setup: %+v", matches)
	}
}
