package main

import (
	"context"
	"flag"
	"fmt"
	"io"
	"time"
)

type usageError string

func (err usageError) Error() string { return string(err) }

func emit(out io.Writer, value any) error { return writeJSON(out, value) }

type action func(context.Context, io.Writer, bool) error

func command(ctx context.Context, name, usage string, args []string, out, errOut io.Writer, asJSON bool, setup func(*flag.FlagSet) action) int {
	flags := flag.NewFlagSet("luminorctl "+name, flag.ContinueOnError)
	flags.SetOutput(errOut)
	flags.Usage = func() {
		fmt.Fprintln(errOut, "Uso: luminorctl [--json] "+name+" "+usage)
		flags.PrintDefaults()
	}
	execute := setup(flags)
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
	if err := execute(ctx, out, asJSON); err != nil {
		fmt.Fprintln(errOut, err)
		if _, ok := err.(usageError); ok {
			return 2
		}
		return 1
	}
	return 0
}

func wantsHelp(arg string) bool {
	return arg == "help" || arg == "-h" || arg == "--help"
}

const commandTimeout = 8 * time.Second
