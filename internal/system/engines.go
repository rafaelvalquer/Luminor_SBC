package system

import (
	"context"
	"os/exec"
	"strings"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

const SignalingUnit = "luminor-sbc-signaling.service"
const MediaUnit = "luminor-sbc-media.service"

type UnitStatus struct {
	Unit   string `json:"unit"`
	Load   string `json:"load_state,omitempty"`
	Active string `json:"active_state,omitempty"`
	Sub    string `json:"sub_state,omitempty"`
	Error  string `json:"error,omitempty"`
}

type Report struct {
	Units      []UnitStatus `json:"units"`
	NG         string       `json:"rtpengine_ng,omitempty"`
	StandardNG string       `json:"rtpengine_standard_ng,omitempty"`
	Healthy    *bool        `json:"healthy,omitempty"`
}

func inspectUnit(ctx context.Context, unit string) UnitStatus {
	status := UnitStatus{Unit: unit}
	if unit != SignalingUnit && unit != MediaUnit {
		status.Error = "unrecognized SBC unit"
		return status
	}
	command := exec.CommandContext(ctx, "/usr/bin/systemctl", "show",
		"--property=LoadState,ActiveState,SubState", "--", unit)
	output, err := command.Output()
	if err != nil {
		status.Error = err.Error()
		return status
	}
	for _, line := range strings.Split(string(output), "\n") {
		key, value, _ := strings.Cut(line, "=")
		switch key {
		case "LoadState":
			status.Load = value
		case "ActiveState":
			status.Active = value
		case "SubState":
			status.Sub = value
		}
	}
	if status.Load == "" || status.Active == "" {
		status.Error = "systemd returned incomplete unit status"
	}
	return status
}

// Inspect queries only the explicitly supported signaling and media units.
func Inspect(ctx context.Context, health bool, units ...string) (Report, bool) {
	report := Report{}
	queryOK, healthy := true, true
	for _, unit := range units {
		status := inspectUnit(ctx, unit)
		report.Units = append(report.Units, status)
		queryOK = queryOK && status.Error == ""
		healthy = healthy && status.Error == "" && status.Load == "loaded" && status.Active == "active"
	}
	if health {
		report.NG = "pong"
		if err := media.Ping(ctx); err != nil {
			report.NG = err.Error()
			healthy = false
		}
		report.Healthy = &healthy
	}
	return report, queryOK && (!health || healthy)
}
