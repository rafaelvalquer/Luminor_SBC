package main

import (
	"context"
	"net/http"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

func healthHistory(client *http.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()

		var snapshot system.HealthSnapshot
		status, err := agentRequest(ctx, client, "/v1/health/history", &snapshot)
		if err != nil || status != http.StatusOK || !validHealthSnapshot(snapshot) {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "health history unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, snapshot)
	}
}

func validHealthSnapshot(snapshot system.HealthSnapshot) bool {
	if (!snapshot.Stale && snapshot.ObservedAt.IsZero()) ||
		len(snapshot.Components) != 2 || snapshot.History == nil || len(snapshot.History) > system.HealthHistoryLimit {
		return false
	}
	var signaling, media bool
	for _, item := range snapshot.Components {
		switch item.Unit {
		case system.SignalingUnit:
			signaling = true
		case system.MediaUnit:
			media = true
		default:
			return false
		}
		if !validHealthStatus(item.Functional) || item.DurationMS < 0 ||
			(item.Process != "running" && item.Process != "stopped" && item.Process != "unknown") ||
			(item.Functional == system.HealthHealthy && (item.Process != "running" || item.ObservedAt.IsZero())) ||
			(snapshot.Stale && (item.Process != "unknown" || item.Functional != system.HealthUnknown)) {
			return false
		}
	}
	if !signaling || !media {
		return false
	}
	for _, event := range snapshot.History {
		if event.ObservedAt.IsZero() || (event.Unit != "" && event.Unit != system.SignalingUnit && event.Unit != system.MediaUnit) ||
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

func validHealthStatus(value system.HealthStatus) bool {
	switch value {
	case system.HealthUnknown, system.HealthHealthy, system.HealthUnavailable:
		return true
	default:
		return false
	}
}
