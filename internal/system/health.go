package system

import "time"

const HealthHistoryLimit = 128

type HealthStatus string

const (
	HealthUnknown     HealthStatus = "unknown"
	HealthHealthy     HealthStatus = "healthy"
	HealthUnavailable HealthStatus = "unavailable"
)

type HealthComponent struct {
	Unit          string           `json:"unit"`
	Process       string           `json:"process"`
	Functional    HealthStatus     `json:"functional"`
	Reason        string           `json:"reason"`
	InvocationID  string           `json:"invocation_id,omitempty"`
	ObservedAt    time.Time        `json:"observed_at"`
	ObservedSince time.Time        `json:"observed_since"`
	LastValidAt   time.Time        `json:"last_valid_at,omitzero"`
	DurationMS    int64            `json:"check_duration_ms"`
	Assessment    HealthAssessment `json:"assessment,omitzero"`
}

// HealthAssessment is the temporal interpretation of probe results.
// Functional still carries the most recent direct observation.
type HealthAssessment struct {
	State string `json:"state"`
	Phase string `json:"phase"`
}

type HealthEvent struct {
	Kind               string           `json:"kind"`
	Unit               string           `json:"unit,omitempty"`
	ObservedAt         time.Time        `json:"observed_at"`
	PreviousObservedAt time.Time        `json:"previous_observed_at,omitzero"`
	Previous           HealthStatus     `json:"previous,omitempty"`
	Current            HealthStatus     `json:"current,omitempty"`
	Reason             string           `json:"reason"`
	Assessment         HealthAssessment `json:"assessment,omitzero"`
}

type HealthSnapshot struct {
	BootID           string             `json:"boot_id,omitempty"`
	ObservedAt       time.Time          `json:"observed_at,omitzero"`
	Components       []HealthComponent  `json:"components"`
	History          []HealthEvent      `json:"history"`
	HistoryTruncated bool               `json:"history_truncated"`
	StorageAvailable bool               `json:"storage_available"`
	Stale            bool               `json:"stale"`
	Transcoding      *TranscodingHealth `json:"transcoding,omitempty"`
}

// TranscodingHealth keeps optional RC.2 evidence compatible with the base health feed.
type TranscodingHealth struct {
	Components       []HealthComponent `json:"components"`
	History          []HealthEvent     `json:"history"`
	HistoryTruncated bool              `json:"history_truncated"`
	StorageAvailable bool              `json:"storage_available"`
}
