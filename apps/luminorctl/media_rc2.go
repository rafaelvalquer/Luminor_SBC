package main

import (
	"context"
	"flag"
	"fmt"
	"io"

	"github.com/rafaelvalquer/Luminor_SBC/internal/media"
	"github.com/rafaelvalquer/Luminor_SBC/internal/system"
)

type rc2MediaObservation struct {
	Instance   system.TranscodingInstance `json:"instance"`
	Statistics *media.Statistics          `json:"statistics"`
	Runtime    *mediaRuntime              `json:"runtime"`
}

func mediaStatusCommand(ctx context.Context, args []string, out, errOut io.Writer, asJSON bool) int {
	flags := flag.NewFlagSet("luminorctl media status", flag.ContinueOnError)
	flags.SetOutput(errOut)
	flags.Usage = func() {
		fmt.Fprintln(errOut, "Uso: luminorctl [--json] media status [--rc2]")
		flags.PrintDefaults()
	}
	rc2 := flags.Bool("rc2", false, "consultar estatísticas das instâncias RC.2 no namespace local")
	if err := flags.Parse(args); err != nil {
		if err == flag.ErrHelp {
			return 0
		}
		return 2
	}
	if flags.NArg() != 0 {
		flags.Usage()
		return 2
	}
	return showStatus(ctx, out, errOut, asJSON, true, *rc2, system.MediaUnit)
}

func readRC2Media(ctx context.Context) []rc2MediaObservation {
	samples := system.ObserveTranscodingNG(ctx)
	out := make([]rc2MediaObservation, 0, len(samples))
	for _, sample := range samples {
		out = append(out, rc2MediaObservation{sample.Instance, sample.Statistics, decodeMediaRuntime(sample.Sample)})
	}
	return out
}

func renderRC2Media(out io.Writer, observations []rc2MediaObservation) {
	for _, item := range observations {
		fmt.Fprintf(out, "NG local %q · %q\n", item.Instance.Engine, item.Instance.Status)
		if item.Statistics != nil {
			fmt.Fprintf(out, "Sessões: %d · mídias transcodificadas: %d\n", item.Statistics.Sessions, item.Statistics.TranscodedMedia)
		}
		if item.Runtime != nil {
			renderMediaRuntime(out, item.Runtime)
		}
	}
}
