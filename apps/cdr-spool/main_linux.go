//go:build linux

package main

import (
	"context"
	"flag"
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
	if config.EVI.Journal != "" || config.EVI.Socket != "" || config.RoutingJournal != "" || *eviUID != "" || *eviGID != "" {
		uid, uidErr := strconv.ParseUint(*eviUID, 10, 32)
		gid, gidErr := strconv.ParseUint(*eviGID, 10, 32)
		if config.EVI.Socket == "" || uidErr != nil || gidErr != nil || uid == 0 || gid == 0 ||
			uid == uint64(^uint32(0)) || gid == uint64(^uint32(0)) {
			slog.Error("EVI requires a socket and dedicated non-root UID and GID")
			return false
		}
		config.EVI.PublisherUID, config.EVI.WriterGID = uint32(uid), uint32(gid)
	}
	if *dsnPath == "" {
		if dir := os.Getenv("CREDENTIALS_DIRECTORY"); dir != "" {
			*dsnPath = filepath.Join(dir, "cdr-postgres-dsn")
		}
	}
	raw, err := os.ReadFile(*dsnPath)
	if err != nil {
		slog.Error("could not read CDR PostgreSQL credential")
		return false
	}
	defer clear(raw)
	dsn := strings.TrimSpace(string(raw))
	if dsn == "" {
		slog.Error("CDR PostgreSQL credential is empty")
		return false
	}
	pg, err := pgxpool.ParseConfig(dsn)
	if err != nil || !filepath.IsAbs(pg.ConnConfig.Host) {
		slog.Error("CDR PostgreSQL credential must select a Unix socket")
		return false
	}
	for _, fallback := range pg.ConnConfig.Fallbacks {
		if !filepath.IsAbs(fallback.Host) {
			slog.Error("CDR PostgreSQL credential must select only Unix sockets")
			return false
		}
	}
	pg.MaxConns = 2
	pg.MinConns, pg.MinIdleConns = 0, 0
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	pool, err := pgxpool.NewWithConfig(ctx, pg)
	if err != nil {
		slog.Error("could not initialize CDR PostgreSQL pool")
		return false
	}
	defer pool.Close()
	if config.RoutingStateDir != "" {
		config.RoutingSink = cdrspool.RoutingSink(pool, *schema)
	}
	if err := cdrspool.Run(ctx, config, cdrspool.PostgresSink(pool, *schema)); err != nil {
		slog.Error("CDR spool stopped", "error", err)
		return false
	}
	return true
}
