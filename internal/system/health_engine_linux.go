package system

import (
	"context"
	"errors"
	"io/fs"
	"os"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

func readEngineHealth(ctx context.Context, sipProbe func(context.Context) error) []HealthComponent {
	components := make([]HealthComponent, 0, 2)
	for _, unit := range []string{SignalingUnit, MediaUnit} {
		start := time.Now()
		component := readEngineProcess(ctx, unit, readRC2Unit)
		if component.Process == "running" {
			if unit == MediaUnit {
				probeEngine(ctx, &component, media.Ping, "ng_pong", "ng_probe_failed", HealthUnavailable)
			} else if sipProbe != nil {
				probeEngine(ctx, &component, sipProbe, "sip_metrics_ok", "sip_metrics_probe_failed", HealthUnknown)
			}
		}
		component.ObservedAt = time.Now().UTC()
		component.DurationMS = time.Since(start).Milliseconds()
		components = append(components, component)
	}
	return components
}

func readEngineProcess(ctx context.Context, unit string, readUnit func(context.Context, string) (rc2Snapshot, error)) HealthComponent {
	part, cancel := context.WithTimeout(ctx, time.Second)
	defer cancel()
	snapshot, err := readUnit(part, unit)
	component := HealthComponent{Unit: unit, Process: "unknown", Functional: HealthUnknown, Reason: "systemd_query_failed"}
	if err != nil {
		return component
	}
	switch {
	case snapshot.load == "loaded" && snapshot.active == "active" && snapshot.sub == "running":
		component.Process, component.Reason = "running", "functional_probe_unavailable"
		if ValidHealthInvocation(snapshot.invocation) {
			component.InvocationID = snapshot.invocation
		}
	case snapshot.load == "not-found" || snapshot.active == "inactive" || snapshot.active == "failed":
		component.Process, component.Functional, component.Reason = "stopped", HealthUnavailable, "unit_not_running"
	default:
		component.Reason = "unit_state_transitional"
	}
	return component
}

func readStandardMediaHealth(ctx context.Context, readUnit func(context.Context, string) (rc2Snapshot, error),
	ping func(context.Context, uint16) error) HealthComponent {
	start := time.Now()
	component := readEngineProcess(ctx, StandardMediaUnit, readUnit)
	if component.Process == "running" {
		if component.InvocationID == "" {
			component.Reason = "systemd_invocation_unavailable"
		} else {
			probeEngine(ctx, &component, func(ctx context.Context) error {
				return ping(ctx, 2224)
			}, "ng_pong", "ng_probe_failed", HealthUnavailable)
			current := readEngineProcess(ctx, StandardMediaUnit, readUnit)
			if current.InvocationID != component.InvocationID {
				component = HealthComponent{Unit: StandardMediaUnit, Process: "unknown",
					Functional: HealthUnknown, Reason: "systemd_invocation_unconfirmed"}
			}
		}
	}
	component.ObservedAt = time.Now().UTC()
	component.DurationMS = time.Since(start).Milliseconds()
	return component
}

func readTranscodingHealth(ctx context.Context) []HealthComponent {
	namespace, _ := os.Readlink("/proc/self/ns/net")
	components := make([]HealthComponent, 0, len(rc2Instances))
	for _, instance := range rc2Instances {
		start := time.Now()
		probeCtx, cancel := context.WithTimeout(ctx, 2*time.Second)
		report := inspectRC2(probeCtx, instance, namespace, readRC2Unit, media.PingLoopback)
		cancel()
		configPath := "/etc/luminor/sbc/rtpengine-rc2-" + instance.variant + ".conf"
		component := rc2HealthComponent(report, func() error {
			_, err := os.Lstat(configPath)
			return err
		})
		component.ObservedAt = time.Now().UTC()
		component.DurationMS = time.Since(start).Milliseconds()
		components = append(components, component)
	}
	return components
}

func rc2HealthComponent(report TranscodingInstance, checkConfig func() error) HealthComponent {
	component := HealthComponent{Unit: report.Unit, Process: "unknown", Functional: HealthUnknown,
		Reason: "rc2_" + report.Status}
	if report.running {
		component.Process = "running"
		if ValidHealthInvocation(report.invocation) {
			component.InvocationID = report.invocation
		}
	}
	switch report.Status {
	case "ready":
		component.Functional = HealthHealthy
	case "ng_unavailable":
		component.Functional = HealthUnavailable
	case "not_running", "not_installed":
		// A disabled unit may still be expected to run when manually configured.
		// Require both systemd state and the absence of its effective configuration.
		if report.Active == "inactive" &&
			(report.unitFileState == "disabled" || report.unitFileState == "masked" ||
				report.unitFileState == "masked-runtime" || report.Status == "not_installed") {
			switch err := checkConfig(); {
			case errors.Is(err, fs.ErrNotExist):
				component.Reason = rc2NotConfigured
				return component
			case err != nil:
				component.Reason = "rc2_configuration_unavailable"
				return component
			}
		}
		if report.Active == "inactive" || report.Active == "failed" {
			component.Process, component.Functional = "stopped", HealthUnavailable
		}
	}
	return component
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
