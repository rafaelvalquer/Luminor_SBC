package system

import (
	"context"
	"encoding/hex"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func readEngineHealth(ctx context.Context, sipProbe func(context.Context) error) []HealthComponent {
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
					probeEngine(ctx, &component, media.Ping, "ng_pong", "ng_probe_failed", HealthUnavailable)
				} else if sipProbe != nil {
					probeEngine(ctx, &component, sipProbe, "sip_metrics_ok", "sip_metrics_probe_failed", HealthUnknown)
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

func probeEngine(ctx context.Context, component *HealthComponent, probe func(context.Context) error, success, failure string, failedStatus HealthStatus) {
	probeCtx, stop := context.WithTimeout(ctx, time.Second)
	defer stop()
	err := probe(probeCtx)
	if ctx.Err() != nil {
		return
	}
	if err == nil {
		component.Functional, component.Reason = HealthHealthy, success
	} else {
		component.Functional, component.Reason = failedStatus, failure
	}
}

func validHealthInvocation(value string) bool {
	raw, err := hex.DecodeString(value)
	return len(raw) == 16 && err == nil && strings.Trim(value, "0") != ""
}
