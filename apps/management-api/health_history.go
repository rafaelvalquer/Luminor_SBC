package main

import (
	"context"
	"net/http"
	"slices"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

const maxAgentHealthHistoryResponse = 192 << 10

func healthHistory(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()

		var snapshot system.HealthSnapshot
		status, err := agentRequestWithLimit(ctx, client, "/v1/health/history", &snapshot, maxAgentHealthHistoryResponse)
		if err != nil || status != http.StatusOK || !validHealthSnapshot(snapshot) {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "health history unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, snapshot)
	}
}

func validHealthSnapshot(snapshot system.HealthSnapshot) bool {
	if !snapshot.Stale && snapshot.ObservedAt.IsZero() {
		return false
	}
	rc2 := snapshot.Transcoding
	return validHealthSeries(snapshot.Components, snapshot.History, snapshot.Stale, system.SignalingUnit, system.MediaUnit) &&
		(rc2 == nil || validHealthSeries(rc2.Components, rc2.History, snapshot.Stale, system.RC2StandardUnit, system.RC2OptimizedUnit)) &&
		validStandardMediaHealth(snapshot.StandardMedia, snapshot.Stale) &&
		(snapshot.Operations == nil || snapshot.Operations.Valid())
}

func validStandardMediaHealth(series *system.HealthSeries, stale bool) bool {
	if series == nil {
		return true
	}
	if !validHealthSeries(series.Components, series.History, stale, system.StandardMediaUnit) {
		return false
	}
	item := series.Components[0]
	if item.InvocationID != "" && !system.ValidHealthInvocation(item.InvocationID) {
		return false
	}
	return item.Functional != system.HealthHealthy || (item.InvocationID != "" && item.Reason == "ng_pong")
}

func validHealthSeries(components []system.HealthComponent, history []system.HealthEvent, stale bool, units ...string) bool {
	if len(components) != len(units) || history == nil || len(history) > system.HealthHistoryLimit {
		return false
	}
	seen := make(map[string]bool, len(units))
	for _, item := range components {
		if !slices.Contains(units, item.Unit) || seen[item.Unit] {
			return false
		}
		seen[item.Unit] = true
		if !validHealthStatus(item.Functional) || item.DurationMS < 0 || !validComponentAssessment(item) ||
			(item.Process != "running" && item.Process != "stopped" && item.Process != "unknown") ||
			(item.Functional == system.HealthHealthy && (item.Process != "running" || item.ObservedAt.IsZero())) ||
			(stale && (item.Process != "unknown" || item.Functional != system.HealthUnknown || item.Assessment != (system.HealthAssessment{}))) {
			return false
		}
	}
	for _, event := range history {
		if event.ObservedAt.IsZero() || !validEventAssessment(event) ||
			(event.Unit != "" && !slices.Contains(units, event.Unit)) ||
			(event.Previous != "" && !validHealthStatus(event.Previous)) ||
			(event.Current != "" && !validHealthStatus(event.Current)) {
			return false
		}
		switch event.Kind {
		case "state_observed", "unit_restarted", "node_restarted", "observation_gap":
		default:
			return false
		}
	}
	return true
}

func validEventAssessment(event system.HealthEvent) bool {
	if event.Assessment == (system.HealthAssessment{}) {
		return true
	}
	if event.Kind != "state_observed" || event.Unit == "" || !validHealthAssessment(event.Assessment) {
		return false
	}
	switch event.Assessment.Phase {
	case "confirmed", "recovering":
		return event.Current == system.HealthHealthy
	case "unmeasured":
		return event.Current == system.HealthUnknown
	case "critical_stop":
		return event.Current == system.HealthUnavailable
	default:
		return event.Current == system.HealthUnavailable ||
			event.Assessment.State == "degraded" && event.Current == system.HealthUnknown
	}
}

func validComponentAssessment(item system.HealthComponent) bool {
	if item.Assessment == (system.HealthAssessment{}) {
		return true
	}
	if item.ObservedAt.IsZero() || !validHealthAssessment(item.Assessment) {
		return false
	}
	switch item.Assessment.Phase {
	case "confirmed", "recovering":
		return item.Process == "running" && item.Functional == system.HealthHealthy
	case "critical_stop":
		return item.Process == "stopped" && item.Functional == system.HealthUnavailable
	case "transient", "sustained":
		return item.Process == "running" && (item.Functional == system.HealthUnavailable ||
			item.Assessment.State == "degraded" && item.Functional == system.HealthUnknown && item.Reason == "sip_metrics_probe_failed")
	default:
		return item.Functional == system.HealthUnknown
	}
}

func validHealthAssessment(assessment system.HealthAssessment) bool {
	switch assessment.Phase {
	case "critical_stop":
		return assessment.State == "unavailable"
	case "sustained":
		return assessment.State == "degraded" || assessment.State == "unavailable"
	case "recovering":
		return assessment.State == "degraded" || assessment.State == "unavailable"
	case "transient":
		return assessment.State == "degraded"
	case "confirmed":
		return assessment.State == "healthy"
	case "unmeasured":
		return assessment.State == "unknown"
	default:
		return false
	}
}

func validHealthStatus(value system.HealthStatus) bool {
	switch value {
	case system.HealthUnknown, system.HealthHealthy, system.HealthUnavailable:
		return true
	default:
		return false
	}
}
