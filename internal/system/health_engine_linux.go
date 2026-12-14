package system

import (
	"context"
	"encoding/hex"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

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
