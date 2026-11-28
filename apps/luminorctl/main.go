package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strings"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
)

var version = "development"

const signalingUnit = "luminor-sbc-signaling.service"
const mediaUnit = "luminor-sbc-media.service"

type unitStatus struct {
	Unit   string `json:"unit"`
	Load   string `json:"load_state,omitempty"`
	Active string `json:"active_state,omitempty"`
	Sub    string `json:"sub_state,omitempty"`
	Error  string `json:"error,omitempty"`
}

type statusReport struct {
	Units    []unitStatus `json:"units"`
	NG       string       `json:"rtpengine_ng,omitempty"`
	Healthy  *bool        `json:"healthy,omitempty"`
}

func inspectUnit(ctx context.Context, unit string) unitStatus {
	status := unitStatus{Unit: unit}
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

func writeJSON(out io.Writer, value any) error {
	encoder := json.NewEncoder(out)
	encoder.SetIndent("", "  ")
	return encoder.Encode(value)
}

func run(args []string, out, errOut io.Writer) int {
	flags := flag.NewFlagSet("luminorctl", flag.ContinueOnError)
	flags.SetOutput(errOut)
	jsonOutput := flags.Bool("json", false, "emit machine-readable output")
	flags.Usage = func() {
		fmt.Fprintln(errOut, "Usage: luminorctl [--json] version|status|health|sip status|media status|media sessions")
	}
	if err := flags.Parse(args); err != nil {
		if err == flag.ErrHelp {
			return 0
		}
		return 2
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	switch strings.Join(flags.Args(), " ") {
	case "version":
		if *jsonOutput {
			if err := writeJSON(out, map[string]string{"version": version}); err != nil {
				fmt.Fprintln(errOut, err)
				return 1
			}
		} else {
			fmt.Fprintln(out, version)
		}
		return 0
	case "status":
		return showStatus(ctx, out, errOut, *jsonOutput, false, signalingUnit, mediaUnit)
	case "health":
		return showStatus(ctx, out, errOut, *jsonOutput, true, signalingUnit, mediaUnit)
	case "sip status":
		return showStatus(ctx, out, errOut, *jsonOutput, false, signalingUnit)
	case "media status":
		return showStatus(ctx, out, errOut, *jsonOutput, true, mediaUnit)
	case "media sessions":
		sessions, err := media.List(ctx)
		if err != nil {
			fmt.Fprintln(errOut, err)
			return 1
		}
		if *jsonOutput {
			if err := writeJSON(out, sessions); err != nil {
				fmt.Fprintln(errOut, err)
				return 1
			}
		} else {
			fmt.Fprintf(out, "Media sessions: %d\n", len(sessions.Calls))
			for _, id := range sessions.Calls {
				fmt.Fprintf(out, "  %q\n", id)
			}
			if sessions.LimitReached {
				fmt.Fprintf(out, "Result reached the listing limit of %d\n", sessions.Limit)
			}
		}
		return 0
	default:
		flags.Usage()
		return 2
	}
}

func showStatus(ctx context.Context, out, errOut io.Writer, asJSON, health bool, units ...string) int {
	report := statusReport{}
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
	if asJSON {
		if err := writeJSON(out, report); err != nil {
			fmt.Fprintln(errOut, err)
			return 1
		}
	} else {
		for _, unit := range report.Units {
			if unit.Error != "" {
				fmt.Fprintf(out, "%s: %s\n", unit.Unit, unit.Error)
			} else {
				fmt.Fprintf(out, "%s: %s/%s (%s)\n", unit.Unit, unit.Active, unit.Sub, unit.Load)
			}
		}
		if report.Healthy != nil {
			fmt.Fprintf(out, "RTPengine NG: %s\nHealthy: %t\n", report.NG, healthy)
		}
	}
	if !queryOK || (health && !healthy) {
		return 1
	}
	return 0
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }
