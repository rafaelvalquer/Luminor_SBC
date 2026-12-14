//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
)

func TestPostgresOutageAcceptsAndReplaysAfterClusterRestart(t *testing.T) {
	if os.Getenv("LUMINOR_LAB_CDR_PG_LIFECYCLE") != "1" {
		t.Skip("requires opt-in to start a temporary PostgreSQL proof cluster")
	}
	if os.Geteuid() == 0 {
		t.Fatal("run the disposable PostgreSQL proof as a non-root user")
	}
	state := t.TempDir()
	data := filepath.Join(state, "pgdata")
	socket, err := os.MkdirTemp("/tmp", "luminor-cdr-pg-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := os.Remove(socket); err != nil {
			t.Error(err)
		}
	})
	run := func(program string, args ...string) {
		t.Helper()
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		if output, err := exec.CommandContext(ctx, program, args...).CombinedOutput(); err != nil {
			t.Fatalf("%s: %v\n%s", program, err, output)
		}
	}
	run("initdb", "-D", data, "--auth=trust", "--username=postgres", "--no-locale")
	settings := "cluster_name = 'luminor-cdr-proof'\nlisten_addresses = ''\nfsync = on\nport = 5432\n" +
		"unix_socket_directories = '" + socket + "'\n"
	if err := os.WriteFile(filepath.Join(data, "postgresql.auto.conf"), []byte(settings), 0600); err != nil {
		t.Fatal(err)
	}
	// These commands can only manage the fresh data directory created above.
	log := filepath.Join(state, "postgres.log")
	run("pg_ctl", "-D", data, "-l", log, "-w", "-t", "10", "start")
	running := true
	t.Cleanup(func() {
		if running {
			run("pg_ctl", "-D", data, "-m", "fast", "-w", "-t", "10", "stop")
		}
	})
	ctx, pool := postgresProofPool(t, socket)
	var connectedData string
	if err := pool.QueryRow(ctx, "SHOW data_directory").Scan(&connectedData); err != nil {
		t.Fatal(err)
	}
	if connectedData != data {
		t.Fatal("the connected PostgreSQL is outside the temporary proof cluster")
	}
	schema := createPostgresProofSchema(t, ctx, pool)
	sink := PostgresSink(pool, schema)

	run("pg_ctl", "-D", data, "-m", "fast", "-w", "-t", "10", "stop")
	running = false
	stoppedAt := time.Now()
	pool.Reset()
	path := exampleDir(t)
	limits := Limits{Events: 2, Bytes: 4096}
	spool := openExample(t, path, limits)
	event := eventExample(1)
	if err := spool.Put(event); err != nil {
		t.Fatalf("accepting an event during PostgreSQL outage: %v", err)
	}
	var connectErr *pgconn.ConnectError
	if err := spool.Replay(ctx, sink); !errors.As(err, &connectErr) {
		t.Fatalf("expected a real PostgreSQL connection error, got %v", err)
	}
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); err != nil {
		t.Fatalf("unacknowledged event not kept in spool: %v", err)
	}
	if err := spool.Close(); err != nil {
		t.Fatal(err)
	}

	run("pg_ctl", "-D", data, "-l", log, "-w", "-t", "10", "start")
	running = true
	reopened := openExample(t, path, limits)
	if err := reopened.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("acknowledged event still pending: %v", err)
	}
	t.Logf("outage and replay through the same sink verified in %s", time.Since(stoppedAt).Round(time.Millisecond))
}
