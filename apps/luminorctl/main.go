package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"slices"
	"strings"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"

	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

var version = "development"

func writeJSON(out io.Writer, value any) error {
	encoder := json.NewEncoder(out)
	encoder.SetIndent("", "  ")
	return encoder.Encode(value)
}

func run(args []string, out, errOut io.Writer) int {
	return runContext(context.Background(), args, out, errOut)
}
func runContext(parent context.Context, args []string, out, errOut io.Writer) int {
	flags := flag.NewFlagSet("luminorctl", flag.ContinueOnError)
	flags.SetOutput(errOut)
	jsonOutput := flags.Bool("json", false, "emit machine-readable output")
	flags.Usage = func() {
		fmt.Fprintln(errOut, "       luminorctl [--json] network check|security status|backup|restore|upgrade|logs|support-bundle|banner [options]")
		fmt.Fprintln(errOut, "Usage: luminorctl [--json] version|status|health|doctor|sip status|sip trunks|sip sessions|media status|media codecs|media sessions|routing test")
		fmt.Fprintln(errOut, "       luminorctl [--json] config validate|apply|versions|rollback|deployment [options]")
	}
	if err := flags.Parse(args); err != nil {
		if err == flag.ErrHelp {
			return 0
		}
		return 2
	}
	ctx, cancel := context.WithTimeout(parent, commandTimeout)
	defer cancel()
	if flags.Arg(0) == "help" {
		flags.Usage()
		return 0
	}
	if wantsHelp(flags.Arg(1)) {
		switch flags.Arg(0) {
		case "config":
			fmt.Fprintln(errOut, "Uso: luminorctl [--json] config validate|apply|versions|rollback|deployment [opções] [ID]")
			return 0
		case "sip", "media":
			fmt.Fprintf(errOut, "Uso: luminorctl [--json] %s status%s\n", flags.Arg(0), map[string]string{"media": "|codecs|sessions", "sip": "|trunks|sessions"}[flags.Arg(0)])
			return 0
		case "status", "health", "version":
			fmt.Fprintf(errOut, "Uso: luminorctl [--json] %s\n", flags.Arg(0))
			return 0
		}
	}
	if flags.NArg() == 3 && wantsHelp(flags.Arg(2)) {
		switch flags.Arg(0) + " " + flags.Arg(1) {
		case "media status":
			return mediaStatusCommand(ctx, []string{"-h"}, out, errOut, *jsonOutput)
		case "sip status", "media sessions":
			fmt.Fprintf(errOut, "Uso: luminorctl [--json] %s %s\n", flags.Arg(0), flags.Arg(1))
			return 0
		}
	}
	switch flags.Arg(0) {
	case "logs":
		return logCommand(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
	case "banner":
		return bannerCommand(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
	case "support-bundle":
		return bundleCommand(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
	}
	if flags.Arg(0) == "doctor" {
		return doctorCommand(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
	}
	if flags.Arg(0) == "config" {
		return runConfig(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
	}
	if code, handled := operationsCommand(ctx, parent, flags.Args(), out, errOut, *jsonOutput); handled {
		return code
	}
	if code, handled := telephonyCommand(ctx, flags.Args(), out, errOut, *jsonOutput); handled {
		return code
	}
	if flags.Arg(0) == "media" && flags.Arg(1) == "status" {
		return mediaStatusCommand(ctx, flags.Args()[2:], out, errOut, *jsonOutput)
	}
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
		return showStatus(ctx, out, errOut, *jsonOutput, false, false, system.SignalingUnit, system.MediaUnit)
	case "health":
		return showStatus(ctx, out, errOut, *jsonOutput, true, false, system.SignalingUnit, system.MediaUnit)
	case "sip status":
		return showStatus(ctx, out, errOut, *jsonOutput, false, false, system.SignalingUnit)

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

func showStatus(ctx context.Context, out, errOut io.Writer, asJSON, health, rc2 bool, units ...string) int {
	report, ok := system.Inspect(ctx, health, units...)
	probe, stop := context.WithTimeout(ctx, 300*time.Millisecond)
	snapshot, _ := cachedHealth(probe)
	stop()
	view := statusReport{Report: report, Host: identifyHost(), Health: snapshot}
	if len(units) == 1 {
		if units[0] == system.SignalingUnit {
			listeners, _ := observeListeners(ctx)
			if listeners != nil {
				listeners = slices.DeleteFunc(listeners, func(item listener) bool { return item.Port != 5060 && item.Port != 5061 })
			}
			view.SIP = &sipStatusDetail{ProcessUptimeSeconds: signalingUptime(ctx), Statistics: signalStatistics(ctx), Listeners: listeners}
		} else {
			limit, cancel := context.WithTimeout(ctx, 1200*time.Millisecond)
			instances := readTranscoding(limit)
			cancel()
			view.Media = mediaStatus(ctx, instances.Instances)
			if rc2 {
				view.Media.RC2 = readRC2Media(ctx)
			}
		}
	} else {
		view.Services = inspectServices(ctx, services[2:])
	}
	if asJSON {
		if err := writeJSON(out, view); err != nil {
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
			fmt.Fprintf(out, "RTPengine NG: %s\nHealthy: %t\n", report.NG, *report.Healthy)
		}
	}
	if !asJSON && view.SIP != nil && view.SIP.Statistics != nil {
		fmt.Fprintf(out, "Transações SIP UAS: %d · UAC: %d\n", view.SIP.Statistics["uas_transactions_total"], view.SIP.Statistics["uac_transactions_total"])
	}
	if !asJSON && view.Media != nil && view.Media.Statistics != nil {
		stats := view.Media.Statistics
		fmt.Fprintf(out, "Sessões reportadas pelo NG: %d · erros de relay: %d\n", stats.Sessions, stats.RelayErrors)
	}
	if !asJSON {
		fmt.Fprintf(out, "Luminor SBC %q · node %q\n", view.Host.Version, view.Host.Node)
		if view.Host.Uptime != nil {
			fmt.Fprintf(out, "Uptime: %.0f s\n", *view.Host.Uptime)
		}
		for _, item := range view.Services {
			fmt.Fprintf(out, "%s: %s · %s\n", item.Component, item.Result, item.Reason)
		}
		if view.SIP != nil {
			if view.SIP.ProcessUptimeSeconds != nil {
				fmt.Fprintf(out, "Uptime do processo OpenSIPS: %.3f s\n", *view.SIP.ProcessUptimeSeconds)
			} else {
				fmt.Fprintln(out, "Uptime do processo OpenSIPS: Unknown")
			}
			for _, item := range view.SIP.Listeners {
				fmt.Fprintf(out, "%s listener %q:%d\n", item.Transport, item.Address, item.Port)
			}
		}
		if view.Media != nil {
			renderMediaRuntime(out, view.Media.Runtime)
			for _, item := range view.Media.Instances {
				fmt.Fprintf(out, "%q: %q\n", item.Engine, item.Status)
			}
			renderRC2Media(out, view.Media.RC2)
		}
	}
	if !asJSON && len(units) == 1 {
		renderObservedHealth(out, snapshot, units[0])
	}
	if len(units) > 1 && !asJSON {
		renderObservedHealth(out, snapshot)
	}
	if !ok {
		return 1
	}
	return 0
}

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	code := runContext(ctx, os.Args[1:], os.Stdout, os.Stderr)
	stop()
	os.Exit(code)
}
