//go:build linux

package cdrspool

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

func TestPostgresRestoreReplaysCopiedJournalsAndBacklog(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	routingTable := pgx.Identifier{schema, "call_routing_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "CREATE TABLE "+routingTable+" (node text, boot text, logical_call text, attempt bigint, "+
		"observed_us bigint NOT NULL, facts jsonb NOT NULL, PRIMARY KEY (node,boot,logical_call,attempt))"); err != nil {
		t.Fatal(err)
	}

	const node = "fixture-node"
	uid, gid := uint32(os.Geteuid()), uint32(os.Getegid())
	write := func(path, body string, mode os.FileMode) {
		t.Helper()
		if err := os.WriteFile(path, []byte(body), mode); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(path, mode); err != nil {
			t.Fatal(err)
		}
	}
	read := func(path string) string {
		t.Helper()
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		return string(raw)
	}
	mkdir := func(mode os.FileMode) string {
		t.Helper()
		dir := filepath.Join(t.TempDir(), "journal")
		if err := os.Mkdir(dir, mode); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(dir, mode); err != nil {
			t.Fatal(err)
		}
		return dir
	}

	// Use the same logical calls in both streams. A is committed in PostgreSQL,
	// B is also durable in the spool, and C has only reached the journal.
	boot := strings.Repeat("b", 32)
	streams := []struct {
		name   string
		lines  [3]string
		decode journalDecoder
		sink   Sink
	}{
		{name: "CDR", decode: parseJournalLine, sink: PostgresSink(pool, schema)},
		{name: "Routing", decode: parseRoutingLine, sink: RoutingSink(pool, schema)},
	}
	var cdrEvents [3]Event
	var routingEvents [3]Event
	type snapshot struct {
		source, predecessor, successor string
		spooledRecord, savedCursor     string
		cursor                         journalCursor
	}
	var snapshots [2]snapshot
	for index, stream := range streams {
		for i, digit := range []string{"a", "b", "c"} {
			prefix := node + "|" + boot + "|" + strings.Repeat(digit, 64)
			if index == 0 {
				stream.lines[i] = prefix + "|opensips|0|cdr.started|1|1728000000|0|0|-|0\n"
			} else {
				stream.lines[i] = "r1|" + prefix + "|1|1728000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0\n"
			}
		}
		snap := &snapshots[index]
		snap.source = filepath.Join(mkdir(0750), "events")
		write(snap.source, stream.lines[0], 0640)
		state := exampleDir(t)
		queue := openExample(t, state, Limits{Events: 8, Bytes: 16384})
		for i, line := range stream.lines {
			event, err := stream.decode([]byte(strings.TrimSuffix(line, "\n")), node)
			if err != nil {
				t.Fatal(err)
			}
			if index == 0 {
				cdrEvents[i] = event
			} else {
				routingEvents[i] = event
			}
		}
		events := cdrEvents
		if index == 1 {
			events = routingEvents
		}
		importSource := func() {
			t.Helper()
			if err := importDecodedJournal(ctx, snap.source, state, node, uid, gid, &snap.cursor, queue.putBatch, stream.decode, index == 0); err != nil {
				t.Fatal(err)
			}
		}
		importSource()
		if err := queue.Replay(ctx, stream.sink); err != nil {
			t.Fatal(err)
		}
		// The source consumer already acknowledged A; B remains durable.
		write(snap.source, stream.lines[0]+stream.lines[1], 0640)
		importSource()
		if err := queue.Close(); err != nil {
			t.Fatal(err)
		}
		snap.spooledRecord = read(filepath.Join(state, eventName(events[1].Identity)))
		snap.savedCursor = read(filepath.Join(state, journalCursorName))
		if err := os.Rename(snap.source, snap.source+".sealed"); err != nil {
			t.Fatal(err)
		}
		write(snap.source, stream.lines[2], 0640)
		snap.predecessor, snap.successor = read(snap.source+".sealed"), read(snap.source)
	}

	dump := filepath.Join(t.TempDir(), "backup.dump")
	run := func(program string, args ...string) {
		t.Helper()
		connection := []string{"--host", pool.Config().ConnConfig.Host, "--port", "5432", "--username", "postgres", "--no-password"}
		cmd := exec.CommandContext(ctx, program, append(connection, args...)...)
		for _, entry := range os.Environ() {
			if !strings.HasPrefix(entry, "PG") {
				cmd.Env = append(cmd.Env, entry)
			}
		}
		if output, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("%s: %v\n%s", program, err, output)
		}
	}
	run("pg_dump", "--schema", schema, "--data-only", "--format=custom", "--file", dump, "postgres")
	var tables []string
	for _, name := range []string{"cdr_event", "cdr_milestone", "commercial_session", "call_routing_attempt"} {
		tables = append(tables, pgx.Identifier{schema, name}.Sanitize())
	}
	if _, err := pool.Exec(ctx, "TRUNCATE "+strings.Join(tables, ", ")); err != nil {
		t.Fatal(err)
	}
	run("pg_restore", "--dbname", "postgres", "--single-transaction", "--exit-on-error", dump)
	expectPostgresEvents(t, ctx, pool, schema, cdrEvents[0])

	for index, stream := range streams {
		t.Run(stream.name, func(t *testing.T) {
			snap := snapshots[index]
			path := filepath.Join(mkdir(0750), "events")
			write(path+".sealed", snap.predecessor, 0640)
			write(path, snap.successor, 0640)
			state := exampleDir(t)
			events := cdrEvents
			if index == 1 {
				events = routingEvents
			}
			write(filepath.Join(state, eventName(events[1].Identity)), snap.spooledRecord, 0600)
			queue := openExample(t, state, Limits{Events: 8, Bytes: 16384})
			cursorPath := filepath.Join(state, journalCursorName)
			write(cursorPath, snap.savedCursor, 0600)
			restoredCursor, err := loadJournalCursor(state)
			if err != nil || restoredCursor != snap.cursor {
				t.Fatalf("could not load the copied source cursor: %+v, %v", restoredCursor, err)
			}
			replay := func() error {
				return importDecodedJournal(ctx, path, state, node, uid, gid, &restoredCursor, queue.putBatch, stream.decode, index == 0)
			}
			if err := replay(); !errors.Is(err, ErrInvalid) || restoredCursor != snap.cursor {
				t.Fatalf("accepted stale cursor from source: %+v, %v", restoredCursor, err)
			}
			if read(cursorPath) != snap.savedCursor {
				t.Fatal("stale cursor changed the copied checkpoint")
			}
			if usage, err := queue.Usage(); err != nil || usage.PendingEvents != 1 {
				t.Fatalf("stale cursor changed the copied backlog: %+v, %v", usage, err)
			}
			if err := os.Remove(cursorPath); err != nil {
				t.Fatal(err)
			}
			restoredCursor, err = loadJournalCursor(state)
			if err != nil || restoredCursor != (journalCursor{}) {
				t.Fatalf("could not start a new checkpoint: %+v, %v", restoredCursor, err)
			}
			// Rebuild both segments; B is deduplicated against the copied queue.
			for range 2 {
				if err := replay(); err != nil {
					t.Fatal(err)
				}
			}
			published := 0
			if err := queue.Replay(ctx, func(ctx context.Context, event Event) error {
				published++
				return stream.sink(ctx, event)
			}); err != nil || published != len(events) {
				t.Fatalf("delivered %d records, expected %d: %v", published, len(events), err)
			}
			active, identity, err := openJournal(path, uid, gid)
			if err != nil {
				t.Fatal(err)
			}
			defer active.Close()
			saved, err := loadJournalCursor(state)
			if err != nil || saved != restoredCursor || !saved.matches(identity) || saved.Offset != int64(len(snap.successor)) {
				t.Fatalf("restored cursor did not reach new active EOF: %+v, %v", saved, err)
			}
			if err := replay(); err != nil {
				t.Fatal(err)
			}
			if usage, err := queue.Usage(); err != nil || usage.PendingEvents != 0 {
				t.Fatalf("replay left a backlog: %+v, %v", usage, err)
			}
		})
	}
	expectPostgresEvents(t, ctx, pool, schema, cdrEvents[0], cdrEvents[1:]...)
	var attempts int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+routingTable).Scan(&attempts); err != nil || attempts != len(routingEvents) {
		t.Fatalf("stored %d routing attempts: %v", attempts, err)
	}
	for _, event := range routingEvents {
		var exact bool
		err := pool.QueryRow(ctx, "SELECT facts=$5::jsonb FROM "+routingTable+
			" WHERE (node,boot,logical_call,attempt)=($1,$2,$3,$4)",
			event.Identity.Node, event.Identity.Boot, event.Identity.Call, event.Attempt, event.CDR).Scan(&exact)
		if err != nil || !exact {
			t.Fatalf("routing facts differ for %s: %v", event.Identity.Call, err)
		}
	}
}
