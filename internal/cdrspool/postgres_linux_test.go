//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

func postgresExample(t *testing.T) (context.Context, *pgxpool.Pool, string) {
	t.Helper()
	socket := os.Getenv("LUMINOR_LAB_CDR_PG_SOCKET")
	if socket == "" {
		t.Skip("requires the disposable PostgreSQL proof cluster")
	}
	ctx, pool := postgresProofPool(t, socket)
	schema := createPostgresProofSchema(t, ctx, pool)
	quoted := pgx.Identifier{schema}.Sanitize()
	t.Cleanup(func() {
		cleanup, stop := context.WithTimeout(context.Background(), 5*time.Second)
		defer stop()
		if _, err := pool.Exec(cleanup, "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
	})
	return ctx, pool, schema
}

func postgresProofPool(t *testing.T, socket string) (context.Context, *pgxpool.Pool) {
	t.Helper()
	if !filepath.IsAbs(socket) {
		t.Fatal("expected an absolute PostgreSQL Unix socket directory")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	t.Cleanup(cancel)
	cfg, err := pgxpool.ParseConfig("host=/run/luminor-cdr-proof port=5432 dbname=postgres user=postgres sslmode=disable")
	if err != nil {
		t.Fatal(err)
	}
	cfg.ConnConfig.Host = socket
	cfg.ConnConfig.Fallbacks = nil
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	var cluster, listen, fsync string
	if err := pool.QueryRow(ctx, "SELECT current_setting('cluster_name'), current_setting('listen_addresses'), current_setting('fsync')").
		Scan(&cluster, &listen, &fsync); err != nil {
		t.Fatal(err)
	}
	if cluster != "luminor-cdr-proof" || listen != "" || fsync != "on" {
		t.Fatal("expected the offline PostgreSQL proof cluster with fsync enabled")
	}

	return ctx, pool
}

func createPostgresProofSchema(t *testing.T, ctx context.Context, pool *pgxpool.Pool) string {
	t.Helper()
	var suffix [8]byte
	rand.Read(suffix[:])
	schema := "cdr_proof_" + hex.EncodeToString(suffix[:])
	quoted := pgx.Identifier{schema}.Sanitize()
	tx, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}

	if _, err := tx.Exec(ctx, "CREATE TABLE "+quoted+".cdr_event (id text PRIMARY KEY, payload bytea NOT NULL)"); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, "CREATE TABLE "+quoted+".commercial_session ("+
		"node text NOT NULL, boot text NOT NULL, logical_call text NOT NULL, PRIMARY KEY (node, boot, logical_call))"); err != nil {
		t.Fatal(err)
	}
	if _, err := tx.Exec(ctx, "CREATE TABLE "+quoted+".cdr_milestone ("+
		"node text NOT NULL, boot text NOT NULL, logical_call text NOT NULL, leg text NOT NULL, "+
		"attempt bigint NOT NULL, phase text NOT NULL, observed_us bigint NOT NULL, sip_response smallint, "+
		"producer_sequence numeric(20, 0) NOT NULL, PRIMARY KEY (node, boot, logical_call, leg, attempt, phase), "+
		"FOREIGN KEY (node, boot, logical_call) REFERENCES "+quoted+".commercial_session (node, boot, logical_call))"); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	return schema
}

func expectPostgresEvents(t *testing.T, ctx context.Context, pool *pgxpool.Pool, schema string, first Event, more ...Event) {
	t.Helper()
	expected := append([]Event{first}, more...)
	events := pgx.Identifier{schema, "cdr_event"}.Sanitize()
	sessions := pgx.Identifier{schema, "commercial_session"}.Sanitize()
	var count, commercial int64
	if err := pool.QueryRow(ctx, "SELECT (SELECT COUNT(*) FROM "+events+"), (SELECT COUNT(*) FROM "+sessions+")").
		Scan(&count, &commercial); err != nil {
		t.Fatal(err)
	}
	expectedSessions := make(map[Identity]struct{})
	for _, event := range expected {
		id := event.Identity
		id.Sequence = 0
		expectedSessions[id] = struct{}{}
	}
	if count != int64(len(expected)) || commercial != int64(len(expectedSessions)) {
		t.Fatalf("stored %d events and %d commercial sessions; want %d events and %d sessions",
			count, commercial, len(expected), len(expectedSessions))
	}
	for id := range expectedSessions {
		var matched bool
		if err := pool.QueryRow(ctx, "SELECT EXISTS(SELECT 1 FROM "+sessions+" WHERE node = $1 AND boot = $2 AND logical_call = $3)",
			id.Node, id.Boot, id.Call).Scan(&matched); err != nil {
			t.Fatal(err)
		}
		if !matched {
			t.Fatal("a commercial session identity was missing")
		}
	}
	for _, event := range expected {
		id, encoded, err := encode(event)
		if err != nil {
			t.Fatal(err)
		}
		var stored []byte
		if err := pool.QueryRow(ctx, "SELECT payload FROM "+events+" WHERE id = $1", id).Scan(&stored); err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(stored, encoded[sha256.Size:]) {
			t.Fatalf("stored event payload changed for sequence %d", event.Identity.Sequence)
		}
	}
}

func TestPostgresReplayAfterCommitAcknowledgmentLost(t *testing.T) {
	t.Parallel()
	ctx, pool, schema := postgresExample(t)
	sink := PostgresSink(pool, schema)
	path := exampleDir(t)
	limits := Limits{Events: 2, Bytes: 4096}
	event := eventExample(1)
	first := openExample(t, path, limits)
	if err := first.Put(event); err != nil {
		t.Fatal(err)
	}

	ackLost := errors.New("committed event acknowledgment withheld from spool")
	if err := first.Replay(ctx, func(ctx context.Context, event Event) error {
		if err := sink(ctx, event); err != nil {
			return err
		}
		return ackLost
	}); !errors.Is(err, ackLost) {
		t.Fatalf("first replay = %v", err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
	if err := first.Close(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); err != nil {
		t.Fatalf("unacknowledged event not kept: %v", err)
	}

	reopened := openExample(t, path, limits)
	if err := reopened.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("acknowledged event still pending: %v", err)
	}

	divergent := event
	divergent.CDR = json.RawMessage(`{"response":503}`)
	if err := reopened.Put(divergent); err != nil {
		t.Fatal(err)
	}
	if err := reopened.Replay(ctx, sink); !errors.Is(err, ErrConflict) {
		t.Fatalf("divergent replay = %v", err)
	}
	expectPostgresEvents(t, ctx, pool, schema, event)
	if _, err := os.Stat(filepath.Join(path, eventName(event.Identity))); err != nil {
		t.Fatalf("divergent event not kept: %v", err)
	}
}

func TestPostgresConcurrentReplayKeepsOneCommercialSession(t *testing.T) {
	t.Parallel()
	ctx, pool, schema := postgresExample(t)
	sink := PostgresSink(pool, schema)
	first, later := eventExample(1), eventExample(2)
	later.Attempt = 3
	later.Leg = "egress-3"
	releases := make(chan struct{})
	outcomes := make(chan error, 3)
	for _, event := range []Event{first, first, later} {
		go func() {
			<-releases
			outcomes <- sink(ctx, event)
		}()
	}
	close(releases)
	for range 3 {
		if err := <-outcomes; err != nil {
			t.Error(err)
		}
	}
	expectPostgresEvents(t, ctx, pool, schema, first, later)
}
