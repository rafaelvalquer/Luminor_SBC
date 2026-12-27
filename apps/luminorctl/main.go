package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"strings"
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
	flags := flag.NewFlagSet("luminorctl", flag.ContinueOnError)
	flags.SetOutput(errOut)
	jsonOutput := flags.Bool("json", false, "emit machine-readable output")
	flags.Usage = func() {
		fmt.Fprintln(errOut, "Usage: luminorctl [--json] version|status|health|sip status|media status|media sessions")
		fmt.Fprintln(errOut, "       luminorctl [--json] config validate|apply|versions|rollback|deployment [options]")
	}
	if err := flags.Parse(args); err != nil {
		if err == flag.ErrHelp {
			return 0
		}
		return 2
	}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	if flags.Arg(0) == "config" {
		return runConfig(ctx, flags.Args()[1:], out, errOut, *jsonOutput)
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
		return showStatus(ctx, out, errOut, *jsonOutput, false, system.SignalingUnit, system.MediaUnit)
	case "health":
		return showStatus(ctx, out, errOut, *jsonOutput, true, system.SignalingUnit, system.MediaUnit)
	case "sip status":
		return showStatus(ctx, out, errOut, *jsonOutput, false, system.SignalingUnit)
	case "media status":
		return showStatus(ctx, out, errOut, *jsonOutput, true, system.MediaUnit)
	case "media sessions":
		sessions, err := media.ConfiguredSessionReader()(ctx)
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
			if len(sessions.Instances) == 0 {
				for _, id := range sessions.Calls {
					fmt.Fprintf(out, "  %q\n", id)
				}
				if sessions.LimitReached {
					fmt.Fprintf(out, "Result reached the listing limit of %d\n", sessions.Limit)
				}
			}
			for _, instance := range sessions.Instances {
				fmt.Fprintf(out, "Set %d: %d\n", instance.SetID, instance.Count)
				for _, id := range sessions.Calls[instance.Offset : instance.Offset+instance.Count] {
					fmt.Fprintf(out, "  %q\n", id)
				}
				if instance.LimitReached {
					fmt.Fprintf(out, "  Partial list, reached the listing limit of %d\n", instance.Limit)
				}
			}
		}
		return 0
	default:
		flags.Usage()
		return 2
	}
}

func showStatus(ctx context.Context, out, errOut io.Writer, asJSON, health bool, units ...string) int {
	report, ok := system.Inspect(ctx, health, units...)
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
			fmt.Fprintf(out, "RTPengine NG: %s\nHealthy: %t\n", report.NG, *report.Healthy)
		}
	}
	if !ok {
		return 1
	}
	return 0
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }
