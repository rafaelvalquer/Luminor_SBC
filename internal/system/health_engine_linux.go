package system

import (
	"context"
	"encoding/hex"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

type HealthStatus string

const (
	HealthUnknown     HealthStatus = "unknown"
	HealthHealthy     HealthStatus = "healthy"
	HealthUnavailable HealthStatus = "unavailable"
)

type HealthComponent struct {
	Unit          string       `json:"unit"`
	Process       string       `json:"process"`
	Functional    HealthStatus `json:"functional"`
	Reason        string       `json:"reason"`
	InvocationID  string       `json:"invocation_id,omitempty"`
	ObservedAt    time.Time    `json:"observed_at"`
	ObservedSince time.Time    `json:"observed_since"`
	LastValidAt   time.Time    `json:"last_valid_at,omitzero"`
	DurationMS    int64        `json:"check_duration_ms"`
}

type HealthEvent struct {
	Kind               string       `json:"kind"`
	Unit               string       `json:"unit,omitempty"`
	ObservedAt         time.Time    `json:"observed_at"`
	PreviousObservedAt time.Time    `json:"previous_observed_at,omitzero"`
	Previous           HealthStatus `json:"previous,omitempty"`
	Current            HealthStatus `json:"current,omitempty"`
	Reason             string       `json:"reason"`
}

type HealthSnapshot struct {
	BootID           string            `json:"boot_id,omitempty"`
	ObservedAt       time.Time         `json:"observed_at,omitzero"`
	Components       []HealthComponent `json:"components"`
	History          []HealthEvent     `json:"history"`
	HistoryTruncated bool              `json:"history_truncated"`
	StorageAvailable bool              `json:"storage_available"`
	Stale            bool              `json:"stale"`
}

func readEngineHealth(ctx context.Context) []HealthComponent {
	components := make([]HealthComponent, 0, 2)
	for _, unit := range []string{SignalingUnit, MediaUnit} {
		start := time.Now()
		part, cancel := context.WithTimeout(ctx, time.Second)
		snapshot, err := readRC2Unit(part, unit)
		cancel()
		component := HealthComponent{Unit: unit, Process: "unknown", Functional: HealthUnknown, Reason: "systemd_query_failed"}
		if err == nil {
			switch {
			case snapshot.load == "loaded" && snapshot.active == "active" && snapshot.sub == "running":
				component.Process, component.Reason = "running", "functional_probe_unavailable"
				if validHealthInvocation(snapshot.invocation) {
					component.InvocationID = snapshot.invocation
				}
				if unit == MediaUnit {
					probeCtx, stop := context.WithTimeout(ctx, time.Second)
					probeErr := media.Ping(probeCtx)
					stop()
					if probeErr == nil {
						component.Functional, component.Reason = HealthHealthy, "ng_pong"
					} else if ctx.Err() == nil {
						component.Functional, component.Reason = HealthUnavailable, "ng_probe_failed"
					}
				}
			case snapshot.load == "not-found" || snapshot.active == "inactive" || snapshot.active == "failed":
				component.Process, component.Functional, component.Reason = "stopped", HealthUnavailable, "unit_not_running"
			default:
				component.Reason = "unit_state_transitional"
			}
		}
		component.ObservedAt = time.Now().UTC()
		component.DurationMS = time.Since(start).Milliseconds()
		components = append(components, component)
	}
	return components
}

func validHealthInvocation(value string) bool {
	raw, err := hex.DecodeString(value)
	return len(raw) == 16 && err == nil && strings.Trim(value, "0") != ""
}
