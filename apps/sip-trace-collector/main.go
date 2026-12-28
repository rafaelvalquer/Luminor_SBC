package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"net"
	"net/netip"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/siptrace"
)

func main() {
	if err := run(); err != 0 {
		os.Exit(err)
	}
}

func run() int {
	if len(os.Args) == 2 {
		switch os.Args[1] {
		case "listener-context-version":
			fmt.Println("b1")
			return 0
		case "listener-context-version-v2":
			fmt.Println("b2")
			return 0
		}
	}
	listen := flag.String("listen", "127.0.0.1:9060", "private HEP3 UDP loopback address")
	listeners := flag.String("sip-listeners", os.Getenv("LUMINOR_SIP_TRACE_LISTENERS"), "comma-separated SIP IP:port values")
	node := flag.String("node", os.Getenv("LUMINOR_SIP_TRACE_NODE"), "stable OpenSIPS/CDR node identifier")
	dsn := flag.String("db-url-file", "", "file with PostgreSQL DSN, defaults to systemd sip-trace-postgres-dsn")
	retention := flag.Duration("retention", 24*time.Hour, "metadata retention period")
	queue := flag.Int("queue", 1024, "maximum queued metadata events")
	level := flag.String("observability-level", os.Getenv("LUMINOR_SIP_TRACE_LEVEL"), "SIP trace level: essential, standard or diagnostic (default standard)")
	until := flag.String("diagnostic-until", os.Getenv("LUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL"), "diagnostic expiry in UTC RFC3339, at most 24 hours ahead")
	flag.Parse()
	if flag.NArg() != 0 || *node == "" || *listeners == "" {
		flag.Usage()
		return 2
	}
	parsed, err := netip.ParseAddrPort(*listen)
	if err != nil {
		slog.Error("invalid SIP trace HEP listener")
		return 2
	}
	config := siptrace.Config{
		Listen: parsed, Node: *node, Retention: *retention, Queue: *queue, Report: report,
		ObservabilityLevel: *level,
	}
	if socket := os.Getenv("NOTIFY_SOCKET"); socket != "" {
		config.OnListen = func() error {
			return notifyReady(os.Getenv("RUNTIME_DIRECTORY"), socket)
		}
	}
	if *until != "" {
		deadline, err := time.Parse(time.RFC3339, *until)
		if err != nil || !strings.HasSuffix(*until, "Z") {
			slog.Error("invalid SIP trace diagnostic expiry, expected UTC RFC3339")
			return 2
		}
		config.DiagnosticUntil = deadline
	}
	for _, listener := range strings.Split(*listeners, ",") {
		item, err := netip.ParseAddrPort(strings.TrimSpace(listener))
		if err != nil {
			slog.Error("invalid SIP trace listener inventory")
			return 2
		}
		config.SIPListeners = append(config.SIPListeners, item)
	}
	if *dsn == "" {
		directory := os.Getenv("CREDENTIALS_DIRECTORY")
		if directory == "" {
			slog.Error("missing SIP trace PostgreSQL credential")
			return 2
		}
		*dsn = filepath.Join(directory, "sip-trace-postgres-dsn")
	}
	pg := postgresConfig(*dsn)
	if pg == nil {
		slog.Error("SIP trace PostgreSQL credential must select only local Unix sockets")
		return 2
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	pool, err := pgxpool.NewWithConfig(ctx, pg)
	if err != nil {
		slog.Error("could not initialize SIP trace PostgreSQL pool")
		return 1
	}
	defer pool.Close()
	if config.ObservabilityLevel == "diagnostic" && config.DiagnosticUntil.After(time.Now()) {
		if err := requireTLSDiagnosticSchema(ctx, pool); err != nil {
			slog.Error("SIP trace diagnostic mode unavailable", "reason", err.Error())
			return 1
		}
	}
	if err := siptrace.Run(ctx, config, siptrace.PostgresStore{Pool: pool}); err != nil {
		slog.Error("SIP trace collector stopped", "reason", err.Error())
		return 1
	}
	return 0
}

func requireTLSDiagnosticSchema(ctx context.Context, pool *pgxpool.Pool) error {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	var available bool
	err := pool.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT FROM pg_catalog.pg_constraint
			WHERE conrelid = to_regclass('luminor.sip_trace_message')
			  AND conname = 'sip_trace_message_tls_diagnostic_pair' AND convalidated
		)`).Scan(&available)
	if err != nil {
		return errors.New("could not verify SIP Ladder diagnostic schema")
	}
	if !available {
		return errors.New("SIP Ladder diagnostic mode requires database migration 00022")
	}
	return nil
}

func notifyReady(directory, socket string) error {
	if err := publishListenerContext(directory, "listener-context", "b1"); err != nil {
		return fmt.Errorf("publish SIP trace listener readiness: %w", err)
	}
	if err := publishListenerContext(directory, "listener-context-v2", "b2"); err != nil {
		return fmt.Errorf("publish SIP trace listener readiness: %w", err)
	}
	connection, err := net.DialTimeout("unixgram", socket, time.Second)
	if err != nil {
		return fmt.Errorf("connect to systemd readiness socket: %w", err)
	}
	defer connection.Close()
	if err := connection.SetWriteDeadline(time.Now().Add(time.Second)); err != nil {
		return err
	}
	_, err = connection.Write([]byte("READY=1"))
	return err
}

func publishListenerContext(directory, marker, version string) error {
	file, err := os.CreateTemp(directory, ".listener-context-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	_, writeErr := fmt.Fprintf(file, "%s %d\n", version, os.Getpid())
	modeErr := file.Chmod(0644)
	closeErr := file.Close()
	if err := errors.Join(writeErr, modeErr, closeErr); err != nil {
		return err
	}
	return os.Rename(file.Name(), filepath.Join(directory, marker))
}

func postgresConfig(path string) *pgxpool.Config {
	raw, err := os.ReadFile(path)
	if err != nil {
		return nil
	}
	defer clear(raw)
	if content := strings.TrimSpace(string(raw)); content != "" {
		pg, err := pgxpool.ParseConfig(content)
		if err == nil && filepath.IsAbs(pg.ConnConfig.Host) {
			for _, fallback := range pg.ConnConfig.Fallbacks {
				if !filepath.IsAbs(fallback.Host) {
					return nil
				}
			}
			pg.MaxConns, pg.MinConns, pg.MinIdleConns = 1, 0, 0
			return pg
		}
	}
	return nil
}

func report(s siptrace.Stats) {
	slog.Info("SIP trace collector counters", "stored", s.Stored, "invalid", s.Invalid, "queue_full", s.QueueFull,
		"trace_limit", s.TraceLimit, "identity_rejected", s.IdentityRejected, "persist_errors", s.PersistErrors,
		"prune_errors", s.PruneErrors, "pruned", s.Pruned, "profile_skipped", s.ProfileSkipped,
		"gap_markers_dropped", s.GapMarkersDropped, "gap_marker_errors", s.GapMarkerErrors)
}
