//go:build linux

package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/cdrspool"
)

func main() {
	if len(os.Args) == 2 && os.Args[1] == "cdr-number-format" {
		fmt.Println("v1")
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "routing-journal-formats" {
		if len(os.Args) != 2 {
			slog.Error("routing journal formats does not accept arguments")
			os.Exit(2)
		}
		fmt.Println("r1 r2")
		return
	}
	if len(os.Args) > 1 && (os.Args[1] == "verify-active-routing-r2" || os.Args[1] == "verify-active-routing-r3" ||
		os.Args[1] == "verify-active-routing-r4" || os.Args[1] == "verify-active-media-m3" ||
		os.Args[1] == "verify-active-media-mf1") {
		if len(os.Args) != 3 {
			slog.Error("routing journal capability requires one absolute journal path")
			os.Exit(2)
		}
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		var verify func(context.Context, string, string) error
		switch os.Args[1] {
		case "verify-active-routing-r2":
			verify = cdrspool.VerifyActiveRoutingProvenance
		case "verify-active-routing-r3":
			verify = cdrspool.VerifyActiveRoutingEvaluation
		case "verify-active-routing-r4":
			verify = cdrspool.VerifyActiveRoutingRelayAffinity
		case "verify-active-media-m3":
			verify = cdrspool.VerifyActiveMediaCodecs
		case "verify-active-media-mf1":
			verify = cdrspool.VerifyActiveMediaRefusal
		}
		err := verify(ctx, "/run/luminor-cdr-metrics/metrics.sock", os.Args[2])
		cancel()
		if err != nil {
			slog.Error("running CDR spool has not confirmed the requested routing capability on this journal", "command", os.Args[1])
			os.Exit(1)
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "routing-relay-affinity-format" {
		if len(os.Args) != 2 {
			slog.Error("routing relay affinity format does not accept arguments")
			os.Exit(2)
		}
		fmt.Println("r4")
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "routing-evaluation-format" {
		if len(os.Args) != 2 {
			slog.Error("routing evaluation format does not accept arguments")
			os.Exit(2)
		}
		fmt.Println("r3")
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "media-observation-format" {
		if len(os.Args) != 2 {
			slog.Error("media observation format does not accept arguments")
			os.Exit(2)
		}
		fmt.Println("m3")
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "media-offer-refusal-format" {
		if len(os.Args) != 2 {
			slog.Error("media offer refusal format does not accept arguments")
			os.Exit(2)
		}
		fmt.Println("mf1")
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "capture-rtcp" {
		if err := captureRTCP(os.Args[2:]); err != nil {
			slog.Error("RTCP capture stopped", "error", err)
			os.Exit(1)
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "serve-rtcp" {
		if err := serveRTCP(os.Args[2:]); err != nil {
			slog.Error("RTCP admission stopped", "error", err)
			os.Exit(1)
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "verify-active-journal-v2" {
		if len(os.Args) != 3 {
			slog.Error("CDR journal capability requires one absolute journal path")
			os.Exit(2)
		}
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		err := cdrspool.VerifyActiveJournalFrame(ctx, "/run/luminor-cdr-metrics/metrics.sock", os.Args[2])
		cancel()
		if err != nil {
			slog.Error("running CDR spool has not confirmed frame v2 on this journal")
			os.Exit(1)
		}
		return
	}
	if len(os.Args) > 1 && os.Args[1] == "verify-journal-recovery" {
		if err := verifyJournalRecovery(os.Args[2:]); err != nil {
			slog.Error("CDR journal recovery preflight failed")
			os.Exit(1)
		}
		return
	}
	if !run() {
		os.Exit(1)
	}
}

func verifyJournalRecovery(args []string) error {
	if len(args) != 4 || !filepath.IsAbs(args[0]) || args[1] == "" {
		return cdrspool.ErrInvalid
	}
	uid, uidErr := strconv.ParseUint(args[2], 10, 32)
	gid, gidErr := strconv.ParseUint(args[3], 10, 32)
	if uidErr != nil || gidErr != nil {
		return cdrspool.ErrInvalid
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	return cdrspool.ValidateJournalRecovery(ctx, args[0], args[1], uint32(uid), uint32(gid), os.Stdin)
}

func run() bool {
	var config cdrspool.ServiceConfig
	flag.StringVar(&config.Node, "node", os.Getenv("LUMINOR_CDR_NODE"), "stable CDR node name")
	flag.StringVar(&config.StateDir, "state-dir", "", "path to the private durable spool directory")
	flag.StringVar(&config.AdmissionSocket, "admission-socket", "", "private Unix packet socket")
	flag.StringVar(&config.MetricsSocket, "metrics-socket", "", "optional Unix stream socket for metrics")
	flag.StringVar(&config.EVI.Socket, "evi-socket", os.Getenv("LUMINOR_CDR_EVI_SOCKET"), "optional private OpenSIPS EVI datagram socket")
	flag.StringVar(&config.EVI.Journal, "evi-journal", os.Getenv("LUMINOR_CDR_EVI_JOURNAL"), "optional local OpenSIPS EVI journal to replay")
	flag.BoolVar(&config.EVI.Batch, "evi-batch", false, "batch queued EVI datagrams when the publisher writes to the configured journal")
	flag.StringVar(&config.RoutingStateDir, "routing-state-dir", os.Getenv("LUMINOR_CDR_ROUTING_STATE_DIR"), "private queue directory for the optional routing journal")
	flag.StringVar(&config.RoutingJournal, "routing-journal", os.Getenv("LUMINOR_CDR_ROUTING_JOURNAL"), "optional explicit Routing Trace journal path")
	flag.StringVar(&config.RTCPWindowJournal, "rtcp-window-journal", os.Getenv("LUMINOR_CDR_RTCP_WINDOW_JOURNAL"), "optional OpenSIPS W2 journal path")
	flag.StringVar(&config.RTCPWindowStateDir, "rtcp-window-state-dir", os.Getenv("LUMINOR_CDR_RTCP_WINDOW_STATE_DIR"), "private queue directory for the W2 journal")
	eviUID := flag.String("evi-uid", os.Getenv("LUMINOR_CDR_EVI_UID"), "numeric UID of the OpenSIPS EVI publisher")
	eviGID := flag.String("evi-gid", os.Getenv("LUMINOR_CDR_EVI_GID"), "numeric GID of the dedicated EVI writer group")
	flag.IntVar(&config.Limits.Events, "max-events", 4096, "maximum queued event count")
	flag.Int64Var(&config.Limits.Bytes, "max-bytes", 32<<20, "maximum queued logical bytes")
	schema := flag.String("db-schema", "luminor", "PostgreSQL schema containing the CDR migration")
	dsnPath := flag.String("db-url-file", "", "path to PostgreSQL DSN file, defaults to systemd cdr-postgres-dsn")
	flag.Parse()
	if value, present := os.LookupEnv("LUMINOR_CDR_EVI_BATCH"); present {
		explicit := false
		flag.Visit(func(option *flag.Flag) {
			if option.Name == "evi-batch" {
				explicit = true
			}
		})
		if !explicit && flag.Set("evi-batch", value) != nil {
			slog.Error("LUMINOR_CDR_EVI_BATCH must be a boolean")
			return false
		}
	}
	if flag.NArg() != 0 || config.AdmissionSocket == "" || config.StateDir == "" || config.Node == "" || *schema == "" {
		flag.Usage()
		return false
	}
	if config.EVI.Batch && (config.EVI.Socket == "" || config.EVI.Journal == "") {
		slog.Error("EVI batching requires an EVI socket and a recoverable journal")
		return false
	}
	rtcpWindows := config.RTCPWindowJournal != "" || config.RTCPWindowStateDir != ""
	if rtcpWindows && (config.RTCPWindowJournal == "" || config.RTCPWindowStateDir == "") {
		slog.Error("W2 requires both a journal and a private queue directory")
		return false
	}
	if config.EVI.Journal != "" || config.EVI.Socket != "" || config.RoutingJournal != "" || rtcpWindows || *eviUID != "" || *eviGID != "" {
		uid, uidErr := strconv.ParseUint(*eviUID, 10, 32)
		gid, gidErr := strconv.ParseUint(*eviGID, 10, 32)
		needsEVISocket := !rtcpWindows || config.EVI.Journal != "" || config.RoutingJournal != ""
		if (needsEVISocket && config.EVI.Socket == "") || uidErr != nil || gidErr != nil || uid == 0 || gid == 0 ||
			uid == uint64(^uint32(0)) || gid == uint64(^uint32(0)) {
			slog.Error("journal and EVI inputs require a dedicated non-root UID and GID; legacy EVI inputs also require a socket")
			return false
		}
		config.EVI.PublisherUID, config.EVI.WriterGID = uint32(uid), uint32(gid)
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	pool, err := openCDRPool(ctx, *dsnPath)
	if err != nil {
		slog.Error(err.Error())
		return false
	}
	defer pool.Close()
	if config.RoutingStateDir != "" {
		config.RoutingSink = cdrspool.RoutingSink(pool, *schema)
	}
	if rtcpWindows {
		config.RTCPWindowSink = cdrspool.RTCPWindowSink(pool, *schema)
	}
	if err := cdrspool.Run(ctx, config, cdrspool.PostgresSink(pool, *schema)); err != nil {
		slog.Error("CDR spool stopped", "error", err)
		return false
	}
	return true
}

func serveRTCP(args []string) error {
	options := flag.NewFlagSet("serve-rtcp", flag.ContinueOnError)
	path := options.String("socket", "", "socket path in a private runtime directory")
	node := options.String("node", os.Getenv("LUMINOR_CDR_NODE"), "stable CDR node name")
	capture := options.Uint64("capture-id", 0, "Capture ID configured for the trusted producer")
	w2 := options.Bool("w2-journal", false, "derive native RTCP bindings from the durable W2 journal")
	schema := options.String("db-schema", "luminor", "PostgreSQL schema containing the RTCP migration")
	dsn := options.String("db-url-file", "", "PostgreSQL DSN file or systemd cdr-postgres-dsn credential")
	if err := options.Parse(args); err != nil {
		return errors.New("invalid RTCP admission options")
	}
	if options.NArg() != 0 || *path == "" || *node == "" || *schema == "" || *capture == 0 || *capture > 1<<32-1 {
		return errors.New("RTCP admission requires a private socket, node and Capture ID")
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	pool, err := openCDRPool(ctx, *dsn)
	if err != nil {
		return err
	}
	defer pool.Close()
	if *w2 {
		return cdrspool.ServeRTCPJournalAdmission(ctx, *path, *node, uint32(*capture), pool, *schema)
	}
	return cdrspool.ServeRTCPAdmission(ctx, *path, *node, uint32(*capture), cdrspool.RTCPObservationSink(pool, *schema))
}

func openCDRPool(ctx context.Context, path string) (*pgxpool.Pool, error) {
	if path == "" {
		if dir := os.Getenv("CREDENTIALS_DIRECTORY"); dir != "" {
			path = filepath.Join(dir, "cdr-postgres-dsn")
		}
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil, errors.New("could not read CDR PostgreSQL credential")
	}
	defer clear(raw)
	dsn := strings.TrimSpace(string(raw))
	if dsn == "" {
		return nil, errors.New("CDR PostgreSQL credential is empty")
	}
	pg, err := pgxpool.ParseConfig(dsn)
	if err != nil || !filepath.IsAbs(pg.ConnConfig.Host) {
		return nil, errors.New("CDR PostgreSQL credential must select a Unix socket")
	}
	for _, fallback := range pg.ConnConfig.Fallbacks {
		if !filepath.IsAbs(fallback.Host) {
			return nil, errors.New("CDR PostgreSQL credential must select only Unix sockets")
		}
	}
	pg.MaxConns = 2
	pg.MinConns, pg.MinIdleConns = 0, 0
	pool, err := pgxpool.NewWithConfig(ctx, pg)
	if err != nil {
		return nil, errors.New("could not initialize CDR PostgreSQL pool")
	}
	return pool, nil
}
