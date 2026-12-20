//go:build linux

package main

import (
	"context"
	"errors"
	"flag"
	"net/netip"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/rafaelvalquer/Luminor_SBC/internal/cdrspool"
)

func captureRTCP(args []string) error {
	var config cdrspool.RTCPCaptureConfig
	options := flag.NewFlagSet("capture-rtcp", flag.ContinueOnError)
	listen := options.String("listen", "", "loopback UDP address and port for HEP v3")
	source := options.String("source", "", "expected loopback IP of the HEP producer")
	captureID := options.Uint64("capture-id", 0, "HEP Capture ID of the producer")
	options.StringVar(&config.AdmissionSocket, "socket", "", "private Unix packet socket of serve-rtcp --w2-journal")
	options.StringVar(&config.Node, "node", os.Getenv("LUMINOR_CDR_NODE"), "stable CDR node name")
	options.StringVar(&config.StateDir, "state-dir", "", "path to the private durable RTCP spool directory")
	options.DurationVar(&config.MaxAge, "max-age", 15*time.Minute, "maximum age of queued RTCP reports")
	options.IntVar(&config.Limits.Events, "max-events", 1024, "maximum queued RTCP report count")
	options.Int64Var(&config.Limits.Bytes, "max-bytes", 16<<20, "maximum queued logical bytes")
	if err := options.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return nil
		}
		return errors.New("invalid RTCP capture options")
	}
	if options.NArg() != 0 || config.AdmissionSocket == "" || config.Node == "" || config.StateDir == "" ||
		*captureID == 0 || *captureID > 1<<32-1 {
		return errors.New("RTCP capture requires a private socket, node, state directory and Capture ID")
	}
	bind, err := netip.ParseAddrPort(*listen)
	if err != nil || !bind.Addr().IsLoopback() || bind.Port() == 0 {
		return errors.New("RTCP capture requires a loopback listen address and port")
	}
	producer, err := netip.ParseAddr(*source)
	if err != nil || !producer.IsLoopback() {
		return errors.New("RTCP capture requires an explicit loopback source IP")
	}
	config.Listen, config.Source, config.CaptureID = bind, producer, uint32(*captureID)

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	return cdrspool.RunRTCPCapture(ctx, config)
}
