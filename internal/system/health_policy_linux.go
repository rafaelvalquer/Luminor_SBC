package system

import (
	"fmt"
	"strconv"
	"time"
)

type HealthPolicy struct {
	failures, successes int
	window              time.Duration
}

// ParseHealthPolicy bounds both the evaluation window and per-component state.
func ParseHealthPolicy(failures, successes, window string) (HealthPolicy, error) {
	policy := HealthPolicy{failures: 3, successes: 2, window: 45 * time.Second}
	for _, setting := range []struct {
		name, value string
		target      *int
	}{{"failures", failures, &policy.failures}, {"successes", successes, &policy.successes}} {
		if setting.value == "" {
			continue
		}
		count, err := strconv.Atoi(setting.value)
		if err != nil || count < 2 || count > 6 {
			return HealthPolicy{}, fmt.Errorf("health policy %s must be an integer from 2 through 6", setting.name)
		}
		*setting.target = count
	}
	if window != "" {
		seconds, err := strconv.Atoi(window)
		if err != nil || seconds < 20 || seconds > 120 {
			return HealthPolicy{}, fmt.Errorf("health policy window must be 20 through 120 seconds")
		}
		policy.window = time.Duration(seconds) * time.Second
	}
	if policy.window < time.Duration(max(policy.failures, policy.successes))*healthInterval {
		return HealthPolicy{}, fmt.Errorf("health policy window is shorter than the configured sample count allows")
	}
	return policy, nil
}

type healthStreak struct {
	kind, confirmedFailure string
	samples                []time.Time
}

func (p HealthPolicy) assess(previous savedHealthComponent, current HealthComponent, reset bool) (HealthAssessment, healthStreak) {
	kind := ""
	switch {
	case current.Process == "stopped":
		return HealthAssessment{"unavailable", "critical_stop"}, healthStreak{confirmedFailure: "critical_failure"}
	case current.Process == "running" && current.Functional == HealthHealthy:
		kind = "success"
	case current.Process == "running" && current.Functional == HealthUnavailable:
		kind = "critical_failure"
	case current.Process == "running" && current.Reason == "sip_metrics_probe_failed":
		kind = "telemetry_failure"
	default:
		return HealthAssessment{"unknown", "unmeasured"}, healthStreak{}
	}
	if reset {
		previous.streak = healthStreak{}
	}
	threshold := p.failures
	if kind == "success" {
		threshold = p.successes
		// Initial valid evidence can establish health. A recovery requires a streak.
		if !previous.RecoveryPending {
			return HealthAssessment{"healthy", "confirmed"}, healthStreak{}
		}
	}
	streak := healthStreak{kind: kind, confirmedFailure: previous.streak.confirmedFailure}
	if previous.streak.kind == kind {
		for _, stamp := range previous.streak.samples {
			if age := current.ObservedAt.Sub(stamp); age > 0 && age <= p.window {
				streak.samples = append(streak.samples, stamp)
			}
		}
	}
	streak.samples = append(streak.samples, current.ObservedAt)
	if len(streak.samples) > threshold {
		streak.samples = streak.samples[len(streak.samples)-threshold:]
	}
	if len(streak.samples) < threshold {
		if kind == "success" {
			state := "degraded"
			if streak.confirmedFailure == "critical_failure" {
				state = "unavailable"
			}
			return HealthAssessment{state, "recovering"}, streak
		}
		if streak.confirmedFailure != kind {
			return HealthAssessment{"degraded", "transient"}, streak
		}
	}
	switch kind {
	case "success":
		return HealthAssessment{"healthy", "confirmed"}, healthStreak{}
	case "critical_failure":
		streak.confirmedFailure = kind
		return HealthAssessment{"unavailable", "sustained"}, streak
	default:
		streak.confirmedFailure = kind
		return HealthAssessment{"degraded", "sustained"}, streak
	}
}
