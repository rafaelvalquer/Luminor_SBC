package system

import (
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"time"
)

type operationsCheckpoint struct {
	Version    int               `json:"version"`
	Sequence   uint64            `json:"sequence"`
	Series     []operationSeries `json:"series"`
	Incidents  []HealthIncident  `json:"incidents"`
	Truncated  bool              `json:"incidents_truncated"`
	Node       string            `json:"node"`
	ObservedAt time.Time         `json:"observed_at"`
}

type operationSeries struct {
	HealthAvailability
	Last HealthComponent `json:"last"`
	Boot string          `json:"boot,omitempty"`
}

// advanceOperations attributes only intervals bracketed by agreeing direct
// samples. Ambiguity changes coverage rather than incident status.
func advanceOperations(previous operationsCheckpoint, now time.Time, boot string, base, rc2 []savedHealthComponent, discontinuity bool) (operationsCheckpoint, bool) {
	next := previous
	if now.After(next.ObservedAt) {
		next.ObservedAt = now
	}
	next.Series = append([]operationSeries(nil), previous.Series...)
	next.Incidents = append([]HealthIncident(nil), previous.Incidents...)
	changed := false
	for _, group := range [][]savedHealthComponent{base, rc2} {
		for _, entry := range group {
			if next.observeComponent(entry.HealthComponent, boot, discontinuity) {
				changed = true
			}
		}
	}
	next.trimResolved()
	return next, changed
}

func (checkpoint *operationsCheckpoint) trimResolved() {
	for len(checkpoint.Incidents) > HealthClosedIncidentLimit {
		oldest, closed := -1, 0
		for index, incident := range checkpoint.Incidents {
			if incident.Status == "open" {
				continue
			}
			closed++
			if oldest == -1 || incident.closedAt().Before(checkpoint.Incidents[oldest].closedAt()) {
				oldest = index
			}
		}
		if closed <= HealthClosedIncidentLimit {
			return
		}
		checkpoint.Incidents = append(checkpoint.Incidents[:oldest], checkpoint.Incidents[oldest+1:]...)
		checkpoint.Truncated = true
	}
}

func (incident HealthIncident) closedAt() time.Time {
	if incident.Status == "dismissed" {
		return incident.DismissedAt
	}
	return incident.RecoveredAt
}

func validOperationsCheckpoint(saved operationsCheckpoint, node string) bool {
	if (saved.Version != 1 && saved.Version != 2) || saved.Node != node || saved.ObservedAt.IsZero() ||
		saved.Sequence < uint64(len(saved.Incidents)) || !saved.snapshot(true).Valid() {
		return false
	}
	if saved.Version == 1 {
		for _, incident := range saved.Incidents {
			if incident.Status == "dismissed" {
				return false
			}
		}
	}
	for _, item := range saved.Series {
		if item.Last.Unit != item.Unit || !item.Last.ObservedAt.Equal(item.Through) {
			return false
		}
	}
	return true
}

func (checkpoint *operationsCheckpoint) observeComponent(current HealthComponent, boot string, discontinuity bool) bool {
	var series *operationSeries
	for i := range checkpoint.Series {
		if checkpoint.Series[i].Unit == current.Unit {
			series = &checkpoint.Series[i]
			break
		}
	}
	if series == nil {
		checkpoint.Series = append(checkpoint.Series, operationSeries{HealthAvailability: HealthAvailability{
			Unit: current.Unit, From: current.ObservedAt,
		}})
		series = &checkpoint.Series[len(checkpoint.Series)-1]
	}
	if current.ObservedAt.Before(series.Through) {
		// Never count overlapping coverage when wall time moves backward.
		changed := series.Boot != ""
		series.Boot = ""
		return changed
	}
	if current.ObservedAt.Equal(series.Through) {
		return false
	}
	elapsed := current.ObservedAt.Sub(series.Through)
	continuous := !discontinuity && !series.Through.IsZero() && elapsed <= 2*healthInterval &&
		boot != "" && boot == series.Boot && current.Process == series.Last.Process &&
		(current.Process == "stopped" || current.InvocationID != "" && current.InvocationID == series.Last.InvocationID)
	if !series.Through.IsZero() {
		switch {
		case continuous && current.Functional == HealthHealthy && series.Last.Functional == HealthHealthy:
			series.AvailableMS += elapsed.Milliseconds()
		case continuous && current.Functional == HealthUnavailable && series.Last.Functional == HealthUnavailable:
			series.UnavailableMS += elapsed.Milliseconds()
		default:
			series.UnknownMS += elapsed.Milliseconds()
		}
	}
	observedFault := continuous && faultObserved(current) && faultObserved(series.Last)
	previousThrough := series.Through
	series.Through, series.Last, series.Boot = current.ObservedAt, current, boot

	for i := range checkpoint.Incidents {
		incident := &checkpoint.Incidents[i]
		if incident.Unit != current.Unit || incident.Status != "open" {
			continue
		}
		if isRC2Unit(current.Unit) && current.Reason == rc2NotConfigured &&
			current.Process == "unknown" && current.Functional == HealthUnknown {
			incident.Status, incident.FinalState = "dismissed", "unknown"
			incident.DismissedAt, incident.LatestEvidence = current.ObservedAt, current.Reason
			return true
		}
		if current.Assessment.Phase == "confirmed" {
			incident.Status, incident.FinalState = "resolved", "healthy"
			incident.RecoveredAt, incident.LatestEvidence = current.ObservedAt, current.Reason
			return true
		}
		if faultObserved(current) {
			incident.LastOccurrenceAt, incident.LatestEvidence = current.ObservedAt, current.Reason
		}
		if observedFault {
			incident.ObservedMS += elapsed.Milliseconds()
			appendObservedIncidentInterval(incident, previousThrough, current.ObservedAt)
		}
		if current.Assessment.State == "unavailable" && incident.Severity != "critical" {
			incident.Severity, incident.FinalState = "critical", "unavailable"
			return true
		}
		return false
	}
	if current.Assessment.Phase != "sustained" && current.Assessment.Phase != "critical_stop" {
		return false
	}
	checkpoint.Sequence++
	sum := sha256.Sum256(fmt.Appendf(nil, "%s\n%s\n%d\n%s", checkpoint.Node, current.Unit, checkpoint.Sequence, current.ObservedAt.Format(time.RFC3339Nano)))
	severity := "warning"
	if current.Assessment.State == "unavailable" {
		severity = "critical"
	}
	checkpoint.Incidents = append(checkpoint.Incidents, HealthIncident{
		ID: hex.EncodeToString(sum[:16]), Unit: current.Unit, Status: "open", Severity: severity,
		InitialState: current.Assessment.State, FinalState: current.Assessment.State,
		StartedAt: current.ObservedAt, LastOccurrenceAt: current.ObservedAt, Reason: current.Reason, LatestEvidence: current.Reason,
	})
	return true
}

func appendObservedIncidentInterval(incident *HealthIncident, from, through time.Time) {
	intervals := append([]HealthIncidentInterval(nil), incident.ObservedIntervals...)
	if last := len(intervals) - 1; last >= 0 && intervals[last].Through.Equal(from) {
		intervals[last].Through = through
	} else {
		intervals = append(intervals, HealthIncidentInterval{From: from, Through: through})
		if len(intervals) > HealthIncidentIntervalLimit {
			intervals = intervals[1:]
			incident.IntervalsTruncated = true
		}
	}
	incident.ObservedIntervals = intervals
}

func resumeIncidentRecovery(checkpoint healthCheckpoint, samples []HealthComponent, incidents []HealthIncident) healthCheckpoint {
	checkpoint.Components = append([]savedHealthComponent(nil), checkpoint.Components...)
	for _, incident := range incidents {
		if incident.Status != "open" {
			continue
		}
		for _, sample := range samples {
			if incident.Unit != sample.Unit {
				continue
			}
			found := false
			for i := range checkpoint.Components {
				if checkpoint.Components[i].Unit == sample.Unit {
					checkpoint.Components[i].RecoveryPending = true
					found = true
					break
				}
			}
			if !found {
				checkpoint.Components = append(checkpoint.Components, savedHealthComponent{
					HealthComponent: HealthComponent{Unit: sample.Unit}, RecoveryPending: true,
				})
			}
			break
		}
	}
	return checkpoint
}

func faultObserved(sample HealthComponent) bool {
	return sample.Functional == HealthUnavailable || sample.Reason == "sip_metrics_probe_failed"
}

func (checkpoint operationsCheckpoint) snapshot(persisted bool) *HealthOperations {
	result := &HealthOperations{Node: checkpoint.Node, ObservedAt: checkpoint.ObservedAt, StorageAvailable: persisted,
		Incidents: append([]HealthIncident{}, checkpoint.Incidents...), IncidentsTruncated: checkpoint.Truncated,
		Availability: make([]HealthAvailability, 0, len(checkpoint.Series))}
	for i := range result.Incidents {
		result.Incidents[i].ObservedIntervals = append([]HealthIncidentInterval(nil), result.Incidents[i].ObservedIntervals...)
	}
	for _, item := range checkpoint.Series {
		result.Availability = append(result.Availability, item.HealthAvailability)
	}
	return result
}
