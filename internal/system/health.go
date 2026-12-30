package system

import (
	"encoding/hex"
	"strings"
	"time"
)

const HealthHistoryLimit = 128
const StandardMediaUnit = "luminor-sbc-media-standard.service"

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

// RC2OutOfScope reports an observed RC.2 instance without effective configuration.
func (component HealthComponent) RC2OutOfScope() bool {
	return isRC2Unit(component.Unit) && component.Reason == rc2NotConfigured &&
		component.Process == "unknown" && component.Functional == HealthUnknown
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
	BootID           string            `json:"boot_id,omitempty"`
	ObservedAt       time.Time         `json:"observed_at,omitzero"`
	Components       []HealthComponent `json:"components"`
	History          []HealthEvent     `json:"history"`
	HistoryTruncated bool              `json:"history_truncated"`
	StorageAvailable bool              `json:"storage_available"`
	Stale            bool              `json:"stale"`
	Transcoding      *HealthSeries     `json:"transcoding,omitempty"`
	StandardMedia    *HealthSeries     `json:"standard_media,omitempty"`
	Operations       *HealthOperations `json:"operations,omitempty"`
}

// HealthSeries keeps optional observations separate from the base health feed.
type HealthSeries struct {
	Components       []HealthComponent `json:"components"`
	History          []HealthEvent     `json:"history"`
	HistoryTruncated bool              `json:"history_truncated"`
	StorageAvailable bool              `json:"storage_available"`
}

func ValidHealthInvocation(value string) bool {
	raw, err := hex.DecodeString(value)
	return len(raw) == 16 && err == nil && strings.Trim(value, "0") != ""
}

const (
	HealthClosedIncidentLimit   = 32
	HealthIncidentIntervalLimit = 4
)

type HealthOperations struct {
	Node               string               `json:"node"`
	ObservedAt         time.Time            `json:"observed_at,omitzero"`
	StorageAvailable   bool                 `json:"storage_available"`
	IncidentsTruncated bool                 `json:"incidents_truncated"`
	Incidents          []HealthIncident     `json:"incidents"`
	Availability       []HealthAvailability `json:"availability"`
}

type HealthIncident struct {
	ID                 string                   `json:"id"`
	Unit               string                   `json:"unit"`
	Severity           string                   `json:"severity"`
	Status             string                   `json:"status"`
	InitialState       string                   `json:"initial_state"`
	FinalState         string                   `json:"final_state"`
	StartedAt          time.Time                `json:"started_at"`
	LastOccurrenceAt   time.Time                `json:"last_occurrence_at"`
	RecoveredAt        time.Time                `json:"recovered_at,omitzero"`
	DismissedAt        time.Time                `json:"dismissed_at,omitzero"`
	ObservedMS         int64                    `json:"observed_ms"`
	Reason             string                   `json:"reason"`
	LatestEvidence     string                   `json:"latest_evidence"`
	ObservedIntervals  []HealthIncidentInterval `json:"observed_intervals,omitempty"`
	IntervalsTruncated bool                     `json:"intervals_truncated,omitempty"`
}

type HealthIncidentInterval struct {
	From    time.Time `json:"from"`
	Through time.Time `json:"through"`
}

type HealthAvailability struct {
	Unit          string    `json:"unit"`
	From          time.Time `json:"from"`
	Through       time.Time `json:"through"`
	AvailableMS   int64     `json:"available_ms"`
	UnavailableMS int64     `json:"unavailable_ms"`
	UnknownMS     int64     `json:"unknown_ms"`
}

func ValidHealthNode(node string) bool {
	if len(node) == 0 || len(node) > 64 {
		return false
	}
	for index, char := range node {
		if char >= 'a' && char <= 'z' || char >= 'A' && char <= 'Z' || char >= '0' && char <= '9' {
			continue
		}
		if index == 0 || (char != '-' && char != '_' && char != '.') {
			return false
		}
	}
	return true
}

func (operations HealthOperations) Valid() bool {
	if !ValidHealthNode(operations.Node) || operations.Incidents == nil || operations.Availability == nil ||
		len(operations.Incidents) > HealthClosedIncidentLimit+4 || len(operations.Availability) > 4 {
		return false
	}
	units := make(map[string]HealthAvailability, len(operations.Availability))
	for _, item := range operations.Availability {
		limit := item.Through.Sub(item.From).Milliseconds()
		if !validOperationUnit(item.Unit) || !units[item.Unit].From.IsZero() || item.From.IsZero() || item.Through.Before(item.From) ||
			item.Through.After(operations.ObservedAt) || item.AvailableMS < 0 || item.AvailableMS > limit ||
			item.UnavailableMS < 0 || item.UnavailableMS > limit-item.AvailableMS ||
			item.UnknownMS < 0 || item.UnknownMS > limit-item.AvailableMS-item.UnavailableMS {
			return false
		}
		units[item.Unit] = item
	}
	open, ids := make(map[string]bool, 4), make(map[string]bool, len(operations.Incidents))
	closed := 0
	for _, incident := range operations.Incidents {
		data, err := hex.DecodeString(incident.ID)
		series, exists := units[incident.Unit]
		if len(data) != 16 || err != nil || ids[incident.ID] || !exists ||
			(incident.Severity != "critical" && incident.Severity != "warning") ||
			(incident.InitialState != "degraded" && incident.InitialState != "unavailable") ||
			(incident.Severity == "warning" && incident.InitialState == "unavailable") ||
			incident.StartedAt.Before(series.From) || incident.LastOccurrenceAt.Before(incident.StartedAt) ||
			incident.LastOccurrenceAt.After(series.Through) || incident.ObservedMS < 0 ||
			incident.ObservedMS > incident.LastOccurrenceAt.Sub(incident.StartedAt).Milliseconds() ||
			len(incident.Reason) == 0 || len(incident.Reason) > 64 ||
			len(incident.LatestEvidence) == 0 || len(incident.LatestEvidence) > 64 || !validIncidentIntervals(incident) {
			return false
		}
		ids[incident.ID] = true
		switch incident.Status {
		case "open":
			if open[incident.Unit] || !incident.RecoveredAt.IsZero() || !incident.DismissedAt.IsZero() ||
				(incident.Severity == "warning" && incident.FinalState != "degraded") ||
				(incident.Severity == "critical" && incident.FinalState != "unavailable") {
				return false
			}
			open[incident.Unit] = true
		case "resolved":
			if !incident.DismissedAt.IsZero() || incident.FinalState != "healthy" || !incident.RecoveredAt.After(incident.LastOccurrenceAt) ||
				incident.RecoveredAt.After(series.Through) {
				return false
			}
			closed++
		case "dismissed":
			if !isRC2Unit(incident.Unit) || incident.FinalState != "unknown" ||
				incident.LatestEvidence != rc2NotConfigured || !incident.RecoveredAt.IsZero() ||
				!incident.DismissedAt.After(incident.LastOccurrenceAt) || incident.DismissedAt.After(series.Through) {
				return false
			}
			closed++
		default:
			return false
		}
	}
	return closed <= HealthClosedIncidentLimit
}

func validIncidentIntervals(incident HealthIncident) bool {
	if len(incident.ObservedIntervals) > HealthIncidentIntervalLimit {
		return false
	}
	previous := incident.StartedAt
	for _, interval := range incident.ObservedIntervals {
		if interval.From.Before(previous) || !interval.Through.After(interval.From) ||
			interval.Through.After(incident.LastOccurrenceAt) {
			return false
		}
		previous = interval.Through
	}
	return true
}

const rc2NotConfigured = "rc2_not_configured"

func isRC2Unit(unit string) bool {
	return unit == RC2StandardUnit || unit == RC2OptimizedUnit
}

func validOperationUnit(unit string) bool {
	return unit == SignalingUnit || unit == MediaUnit || isRC2Unit(unit)
}
