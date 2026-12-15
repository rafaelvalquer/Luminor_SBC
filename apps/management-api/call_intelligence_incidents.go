package main

import (
	"context"
	"errors"
	"net/http"
	"slices"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

type callIncidentMatch struct {
	Incident         system.HealthIncident `json:"incident"`
	Phases           []string              `json:"phases"`
	ComponentBasis   string                `json:"component_basis"`
	ObservedPointsUS []int64               `json:"observed_points_us"`
}

type callIncidentReport struct {
	Status  string              `json:"status"`
	Partial bool                `json:"partial"`
	Matches []callIncidentMatch `json:"matches"`
}

type callIncidentWindow struct {
	phase      string
	start, end time.Time
	media      bool
	inclusive  bool
}

func callIntelligenceIncidents(pool *pgxpool.Pool, agent *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id, cursor, valid := parseCallIntelligenceQuery(r.URL.RawQuery)
		if !valid || cursor != (callIntelligenceCursor{}) || r.URL.Query().Has("after") {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call identity"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		overview, err := callIncidentOverview(ctx, pool, id)
		if errors.Is(err, pgx.ErrNoRows) {
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "call not found"})
			return
		}
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "call observation unavailable"})
			return
		}
		windows := observedCallIncidentWindows(overview)
		if len(windows) == 0 {
			jsonResponse(w, http.StatusOK, callIncidentReport{"insufficient_call_evidence", true, []callIncidentMatch{}})
			return
		}
		var snapshot system.HealthSnapshot
		if agent == nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "incident history unavailable"})
			return
		}
		status, err := agentRequest(ctx, agent, "/v1/health/history", &snapshot)
		if err != nil || status != http.StatusOK || !validHealthSnapshot(snapshot) {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "incident history unavailable"})
			return
		}
		report := correlateCallIncidents(id.Node, windows, snapshot.Operations)
		report.Partial = report.Partial || incompleteCallIncidentEvidence(overview)
		jsonResponse(w, http.StatusOK, report)
	}
}

func incompleteCallIncidentEvidence(overview callIntelligenceOverview) bool {
	start, end, answer := overview.StartedUS, overview.EndedUS, overview.AnsweredUS
	return start == nil || end == nil || *start <= 0 || *end < *start || overview.ObservationLostUS != nil ||
		(answer != nil && (*answer < *start || *answer > *end))
}

func callIncidentOverview(ctx context.Context, pool *pgxpool.Pool, identity callIntelligenceIdentity) (callIntelligenceOverview, error) {
	var overview callIntelligenceOverview
	if pool == nil {
		return overview, errors.New("database unavailable")
	}
	err := pool.QueryRow(ctx, `SELECT
		    max(m.observed_us) FILTER (WHERE m.phase='cdr.started'),
		    max(m.observed_us) FILTER (WHERE m.phase='cdr.progressed'),
		    max(m.observed_us) FILTER (WHERE m.phase='cdr.answered'),
		    max(m.observed_us) FILTER (WHERE m.phase='cdr.ended'),
		    max(m.observed_us) FILTER (WHERE m.phase='cdr.observation_lost')
		FROM luminor.commercial_session AS c
		LEFT JOIN luminor.cdr_milestone AS m ON
		    (m.node,m.boot,m.logical_call)=(c.node,c.boot,c.logical_call)
		    AND m.leg='' AND m.attempt=0 AND m.phase IN `+callIntelligencePhasesSQL+`
		WHERE (c.node,c.boot,c.logical_call)=($1,$2,$3)
		GROUP BY c.node,c.boot,c.logical_call`, identity.Node, identity.Boot, identity.Call).
		Scan(&overview.StartedUS, &overview.ProgressedUS, &overview.AnsweredUS, &overview.EndedUS, &overview.ObservationLostUS)
	return overview, err
}

func observedCallIncidentWindows(overview callIntelligenceOverview) []callIncidentWindow {
	toTime := func(us *int64) time.Time {
		if us == nil || *us <= 0 {
			return time.Time{}
		}
		return time.UnixMicro(*us).UTC()
	}
	start, progress := toTime(overview.StartedUS), toTime(overview.ProgressedUS)
	answer, end, lost := toTime(overview.AnsweredUS), toTime(overview.EndedUS), toTime(overview.ObservationLostUS)
	windows := make([]callIncidentWindow, 0, 3)
	add := func(phase string, from, until time.Time, media, inclusive bool) {
		if from.IsZero() {
			return
		}
		if until.Before(from) || (!lost.Before(from) && lost.Before(until)) {
			until = from
		}
		windows = append(windows, callIncidentWindow{phase, from, until, media, inclusive})
	}
	setupEnd := answer
	if setupEnd.IsZero() || (!end.Before(start) && end.Before(setupEnd)) {
		setupEnd = end
	}
	useProgress := setupEnd.Before(start) || (!lost.Before(start) && lost.Before(setupEnd))
	if useProgress {
		setupEnd = progress
	}
	add("setup", start, setupEnd, true, useProgress)
	if !answer.IsZero() && (start.IsZero() || !answer.Before(start)) && (end.IsZero() || !end.Before(answer)) {
		add("media", answer, end, true, false)
	}
	if !end.IsZero() && (start.IsZero() || !end.Before(start)) {
		add("termination", end, end, !answer.IsZero() && !answer.After(end) && (start.IsZero() || !answer.Before(start)), true)
	}
	return windows
}

func correlateCallIncidents(node string, windows []callIncidentWindow, operations *system.HealthOperations) callIncidentReport {
	result := callIncidentReport{Status: "no_health_coverage", Partial: true, Matches: []callIncidentMatch{}}
	if operations == nil || operations.Node != node {
		return result
	}
	result.Partial = operations.IncidentsTruncated || !operations.StorageAvailable
	for _, window := range windows {
		for _, item := range operations.Availability {
			if window.includesUnit(item.Unit) && window.overlaps(item.From, item.Through) {
				result.Status = "available"
			}
		}
		for _, unit := range []string{system.SignalingUnit, system.MediaUnit} {
			if window.includesUnit(unit) && !operationCoversWindow(operations.Availability, unit, window) {
				result.Partial = true
			}
		}
	}
	for _, incident := range operations.Incidents {
		match := callIncidentMatch{Incident: incident, ComponentBasis: "cdr_signaling"}
		if incident.Unit == system.MediaUnit {
			match.ComponentBasis = "node_media_window"
		}
		for _, window := range windows {
			if !window.includesUnit(incident.Unit) || !window.overlaps(incident.StartedAt, incident.LastOccurrenceAt) {
				continue
			}
			if incident.IntervalsTruncated || (len(incident.ObservedIntervals) == 0 && incident.ObservedMS > 0) {
				result.Partial = true
			}
			if window.matchesIncidentEvidence(incident) {
				match.Phases = append(match.Phases, window.phase)
			}
		}
		if len(match.Phases) > 0 {
			match.ObservedPointsUS = incidentObservedPointsUS(incident, windows)
			result.Matches = append(result.Matches, match)
		}
	}
	sort.SliceStable(result.Matches, func(i, j int) bool {
		return result.Matches[i].Incident.StartedAt.After(result.Matches[j].Incident.StartedAt)
	})
	return result
}

func incidentObservedPointsUS(incident system.HealthIncident, windows []callIncidentWindow) []int64 {
	points := make([]int64, 0, 2+2*len(incident.ObservedIntervals))
	add := func(point time.Time) {
		for _, window := range windows {
			if window.includesUnit(incident.Unit) && window.overlaps(point, point) {
				points = append(points, point.UnixMicro())
				return
			}
		}
	}
	// Only retained observation timestamps are points. Overlapping an interval
	// with a call window does not create an observation at the window boundary.
	add(incident.StartedAt)
	add(incident.LastOccurrenceAt)
	for _, interval := range incident.ObservedIntervals {
		add(interval.From)
		add(interval.Through)
	}
	slices.Sort(points)
	return slices.Compact(points)
}

func (w callIncidentWindow) includesUnit(unit string) bool {
	return unit == system.SignalingUnit || (w.media && unit == system.MediaUnit)
}

func (w callIncidentWindow) overlaps(start, end time.Time) bool {
	if w.start.Equal(w.end) || w.inclusive {
		return !start.After(w.end) && !end.Before(w.start)
	}
	return start.Before(w.end) && !end.Before(w.start)
}

func (w callIncidentWindow) matchesIncidentEvidence(incident system.HealthIncident) bool {
	if w.overlaps(incident.StartedAt, incident.StartedAt) || w.overlaps(incident.LastOccurrenceAt, incident.LastOccurrenceAt) {
		return true
	}
	for _, item := range incident.ObservedIntervals {
		if w.overlaps(item.From, item.Through) {
			return true
		}
	}
	return false
}

func operationCoversWindow(availability []system.HealthAvailability, unit string, window callIncidentWindow) bool {
	for _, item := range availability {
		if item.Unit == unit {
			return item.UnknownMS == 0 && !item.From.After(window.start) && !item.Through.Before(window.end)
		}
	}
	return false
}
