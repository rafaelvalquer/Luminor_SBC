//go:build linux

package cdrspool

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

func w2TestRecords() (string, string) {
	identity := "w2|fixture-node|" + strings.Repeat("a", 32) + "|" + strings.Repeat("b", 64) + "|2|" +
		strings.Repeat("c", 64) + "|br2|"
	generation := strings.Repeat("d", 32)
	return identity + "open|" + generation + "|7|0|1000000|1000001|0|1|1",
		identity + "close|" + generation + "|7|0|1000000|1000004|0|0|2"
}

func TestRTCPWindowJournalRestartAndRotation(t *testing.T) {
	root, err := os.MkdirTemp("", "rtcp-w2-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(root) })
	cdr, win, upstream, admission := filepath.Join(root, "cdr"), filepath.Join(root, "w2"),
		filepath.Join(root, "upstream"), filepath.Join(root, "admission")
	for _, dir := range []string{cdr, win, upstream, admission} {
		if err := os.Mkdir(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}

	uid, gid := os.Geteuid(), os.Getegid()
	if uid == 0 {
		uid, gid = 65534, 65534
	}
	if err := os.Chown(upstream, uid, gid); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(upstream, 0750); err != nil {
		t.Fatal(err)
	}
	source := filepath.Join(upstream, "windows")
	write := func(path, line string) {
		t.Helper()
		if err := os.WriteFile(path, []byte(line+"\n"), 0640); err != nil {
			t.Fatal(err)
		}
		if err := os.Chown(path, uid, gid); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(path, 0640); err != nil {
			t.Fatal(err)
		}
	}
	open, closeRecord := w2TestRecords()
	write(source, open)
	w2Sink := func(context.Context, Event) error { return errors.New("fixture database unavailable") }
	config := ServiceConfig{
		Node: "fixture-node", StateDir: cdr, AdmissionSocket: filepath.Join(admission, "events.sock"),
		RTCPWindowJournal: source, RTCPWindowStateDir: win, RTCPWindowSink: w2Sink,
		EVI: EVIConfig{PublisherUID: uint32(uid), WriterGID: uint32(gid)}, Limits: Limits{Events: 1, Bytes: 8192},
	}
	start := func(config ServiceConfig) func() {
		t.Helper()
		ctx, cancel := context.WithCancel(t.Context())
		done := make(chan error, 1)
		go func() { done <- Run(ctx, config, func(context.Context, Event) error { return nil }) }()
		stopped := false
		stop := func() {
			t.Helper()
			if stopped {
				return
			}
			stopped = true
			cancel()
			select {
			case err := <-done:
				if err != nil {
					t.Error(err)
				}
			case <-time.After(15 * time.Second):
				t.Error("spool service shutdown timed out")
			}
		}
		t.Cleanup(stop)
		return stop
	}

	// Validate the actual stream setup before starting workers.
	bad := config
	bad.RTCPWindowStateDir = cdr
	if stop, err := startRTCPWindowReplay(t.Context(), bad, admission); err == nil {
		_ = stop()
		t.Fatal("RTCP and CDR accepted the same state directory")
	}
	bad = config
	bad.RoutingJournal = source + ".sealed"
	if stop, err := startRTCPWindowReplay(t.Context(), bad, admission); !errors.Is(err, ErrInvalid) {
		if stop != nil {
			_ = stop()
		}
		t.Fatalf("accepted conflicting routing path: %v", err)
	}

	bad = config
	bad.RTCPWindowJournal = filepath.Join(upstream, strings.Repeat("a", 248))
	if stop, err := startRTCPWindowReplay(t.Context(), bad, admission); !errors.Is(err, ErrInvalid) {
		if stop != nil {
			_ = stop()
		}
		t.Fatalf("accepted a basename too long for the rotation marker: %v", err)
	}
	privateUnderPublisher := filepath.Join(upstream, "private-state")
	if err := os.Mkdir(privateUnderPublisher, 0700); err != nil {
		t.Fatal(err)
	}
	alias := filepath.Join(root, "upstream-alias")
	if err := os.Symlink(upstream, alias); err != nil {
		t.Fatal(err)
	}
	bad = config
	bad.RTCPWindowStateDir = filepath.Join(alias, filepath.Base(privateUnderPublisher))
	if stop, err := startRTCPWindowReplay(t.Context(), bad, admission); err == nil {
		_ = stop()
		t.Fatal("accepted a spool directory under the publisher via a symlink")
	}

	stop := start(config)
	waitCursor := func(match func(journalCursor) bool) journalCursor {
		t.Helper()
		for deadline := time.Now().Add(8 * time.Second); time.Now().Before(deadline); {
			cursor, err := loadJournalCursor(win)
			if err == nil && match(cursor) {
				return cursor
			}
			time.Sleep(20 * time.Millisecond)
		}
		t.Fatal("durable W2 cursor did not reach the expected inode and offset")
		return journalCursor{}
	}
	original := waitCursor(func(c journalCursor) bool { return c.Inode != 0 && c.Offset == int64(len(open)+1) })
	var descriptor admissionDescriptor
	for deadline := time.Now().Add(4 * time.Second); time.Now().Before(deadline); {
		raw, err := os.ReadFile(filepath.Join(admission, "admission.json"))
		if err == nil && json.Unmarshal(raw, &descriptor) == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	normal := eventExample(1)
	normal.Identity.Node, normal.Identity.Boot = descriptor.Node, descriptor.Generation
	packet, _ := admissionPacket(t, normal)
	conn, err := net.DialUnix("unixpacket", nil, &net.UnixAddr{Name: descriptor.Socket, Net: "unixpacket"})
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close()
	if err := conn.SetDeadline(time.Now().Add(2 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Write(packet); err != nil {
		t.Fatal(err)
	}
	var reply [64]byte
	n, err := conn.Read(reply[:])
	if err != nil || string(reply[:n]) != admissionAck {
		t.Fatalf("W2 backlog affected the CDR admission: %q, %v", reply[:n], err)
	}
	stop()

	// The producer retains the closed predecessor until the cursor handoff.
	if err := os.Rename(source, source+".sealed"); err != nil {
		t.Fatal(err)
	}
	write(source, closeRecord)
	delivered := make(chan Event, 2)
	config.RTCPWindowSink = func(ctx context.Context, event Event) error {
		select {
		case delivered <- event:
			return nil
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	stop = start(config)
	seen := make(map[uint64]bool)
	for range 2 {
		select {
		case got := <-delivered:
			if seen[got.Identity.Sequence] {
				t.Fatalf("duplicate sequence after normal restart: %d", got.Identity.Sequence)
			}
			seen[got.Identity.Sequence] = true
		case <-time.After(8 * time.Second):
			t.Fatal("missing replay from journal predecessor or successor")
		}
	}
	if !seen[uint64(2)<<32|1] || !seen[uint64(2)<<32|2] {
		t.Fatalf("unexpected W2 identities: %v", seen)
	}
	waitCursor(func(c journalCursor) bool { return c.Inode != original.Inode && c.Offset == int64(len(closeRecord)+1) })
	stop()

	// A different producer identity cannot authenticate the same file.
	var cursor journalCursor
	err = importDecodedJournal(t.Context(), source, win, "fixture-node", uint32(uid)^1, uint32(gid), &cursor,
		func([]Event) (int, error) { t.Error("unauthenticated source reached the spool"); return 0, ErrInvalid },
		parseRTCPWindowEvent, false)
	if !errors.Is(err, ErrInvalid) || cursor != (journalCursor{}) {
		t.Fatalf("unauthenticated source advanced cursor: %+v, %v", cursor, err)
	}
}

func installRTCPWindowMigration(t *testing.T, ctx context.Context, executor *pgxpool.Pool, schema string) {
	t.Helper()
	for _, migration := range []string{"00019_call_media_rtcp_window.sql", "00020_call_media_rtcp_window_conflict.sql"} {
		data, err := os.ReadFile(filepath.Join("..", "..", "database", "migrations", migration))
		if err != nil {
			t.Fatal(err)
		}
		up, _, found := strings.Cut(string(data), "-- +goose Down")
		if !found {
			t.Fatal("missing RTCP window migration boundary")
		}
		if _, err := executor.Exec(ctx, strings.ReplaceAll(up, "luminor.", pgx.Identifier{schema}.Sanitize()+".")); err != nil {
			t.Fatal(err)
		}
	}
}

func TestPostgresRTCPWindowReceiptsAreImmutable(t *testing.T) {
	ctx, pool, schema := postgresExample(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	sink := RTCPWindowSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	open, closeRecord := w2TestRecords()
	// The closing record can be replayed by hash order before the first.
	for _, line := range []string{closeRecord, open, open} {
		event, err := parseRTCPWindowEvent([]byte(line), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		if err := sink(ctx, event); err != nil {
			t.Fatal(err)
		}
	}
	for _, line := range []string{strings.TrimSuffix(strings.Replace(open, "w2|", "w1|", 1), "|1"),
		strings.Replace(open, "|fixture-node|", "|another-node|", 1)} {
		if _, err := parseRTCPWindowEvent([]byte(line), "fixture-node"); !errors.Is(err, ErrInvalid) {
			t.Fatalf("unexpected acceptance of legacy or foreign record: %v", err)
		}
	}
	conflict, err := parseRTCPWindowEvent([]byte(strings.Replace(open, "|1000001|", "|1000002|", 1)), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	queue := openExample(t, exampleDir(t), Limits{Events: 4, Bytes: 8192})
	previous, err := parseRTCPWindowEvent([]byte(open), "fixture-node")
	if err != nil {
		t.Fatal(err)
	}
	previous.Identity.Call = previous.Identity.Call[:64] // A durable record from migration 19.
	for _, event := range []Event{previous, conflict, conflict} {
		if err := queue.Put(event); err != nil {
			t.Fatal(err)
		}
	}
	if err := queue.Replay(ctx, sink); err != nil {
		t.Fatal(err)
	}
	var variants int
	conflictTable := pgx.Identifier{schema, "call_media_rtcp_window_conflict"}.Sanitize()
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+conflictTable).Scan(&variants); err != nil || variants != 1 {
		t.Fatalf("expected exactly one retained variant, got %d: %v", variants, err)
	}
	conflict.Attempt++
	if err := sink(ctx, conflict); !errors.Is(err, ErrInvalid) {
		t.Fatalf("expected forged envelope rejection, got %v", err)
	}
	table := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	result, err := pool.Query(ctx, "SELECT record FROM "+table+" ORDER BY serial")
	if err != nil {
		t.Fatal(err)
	}
	records, err := pgx.CollectRows(result, pgx.RowTo[string])
	if err != nil || len(records) != 2 || records[0] != open || records[1] != closeRecord {
		t.Fatalf("conflict or replay changed the records: count=%d, err=%v", len(records), err)
	}

	parallelCall := strings.Repeat("e", 64)
	newOpen := strings.Replace(open, strings.Repeat("b", 64), parallelCall, 1)
	start, resultErr := make(chan struct{}), make(chan error, 2)
	for _, line := range []string{newOpen, strings.Replace(newOpen, "|1000001|", "|1000002|", 1)} {
		event, err := parseRTCPWindowEvent([]byte(line), "fixture-node")
		if err != nil {
			t.Fatal(err)
		}
		go func() {
			<-start
			resultErr <- sink(ctx, event)
		}()
	}
	close(start)
	for range 2 {
		if err := <-resultErr; err != nil {
			t.Fatal(err)
		}
	}
	var canonicals int
	if err := pool.QueryRow(ctx, "SELECT (SELECT count(*) FROM "+table+" WHERE logical_call=$1),"+
		" (SELECT count(*) FROM "+conflictTable+" WHERE logical_call=$1)", parallelCall).Scan(&canonicals, &variants); err != nil ||
		canonicals != 1 || variants != 1 {
		t.Fatalf("expected one original and one variant from concurrent writers, got %d + %d: %v", canonicals, variants, err)
	}
}

// TestPostgresRTCPWindowServiceLoadsCapturedJournal exercises the normal
// cdr-spool command with receipts written by the OpenSIPS W2 candidate.
func TestPostgresRTCPWindowServiceLoadsCapturedJournal(t *testing.T) {
	proof, binary := os.Getenv("LUMINOR_RTCP_WINDOW_JOURNAL_PROOF_DIR"), os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY")
	if proof == "" || binary == "" {
		t.Skip("requires the Linux spool executable and the captured journal")
	}
	raw, err := os.ReadFile(filepath.Join(proof, "windows.w2"))
	if os.IsNotExist(err) {
		t.Skip("requires the W2 candidate journal")
	}
	if err != nil {
		t.Fatal(err)
	}
	ctx, pool, schema := postgresExample(t)
	installRTCPWindowMigration(t, ctx, pool, schema)
	_ = rtcpWriterProof(t, ctx, pool, schema) // Grants schema traversal to the proof role.

	root, err := os.MkdirTemp("", "rtcp-w2-cli-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(root) })
	cdr, w2, upstream, admission := filepath.Join(root, "cdr"), filepath.Join(root, "w2"),
		filepath.Join(root, "upstream"), filepath.Join(root, "admission")
	for _, dir := range []string{cdr, w2, upstream, admission} {
		if err := os.Mkdir(dir, 0700); err != nil {
			t.Fatal(err)
		}
	}
	uid, gid := os.Geteuid(), os.Getegid()
	if uid == 0 {
		uid, gid = 65534, 65534
	}
	journal := filepath.Join(upstream, "windows")
	if err := os.WriteFile(journal, raw, 0640); err != nil {
		t.Fatal(err)
	}
	for path, mode := range map[string]os.FileMode{upstream: 0750, journal: 0640} {
		if err := os.Chown(path, uid, gid); err != nil {
			t.Fatal(err)
		}
		if err := os.Chmod(path, mode); err != nil {
			t.Fatal(err)
		}
	}
	dsnFile := filepath.Join(root, "dsn")
	dsn := "host=" + os.Getenv("LUMINOR_LAB_CDR_PG_SOCKET") + " dbname=postgres user=postgres sslmode=disable options='-c role=luminor_cdr_writer'"
	if err := os.WriteFile(dsnFile, []byte(dsn), 0600); err != nil {
		t.Fatal(err)
	}
	command := exec.Command(binary, "--node", "fixture-node", "--state-dir", cdr,
		"--admission-socket", filepath.Join(admission, "events.sock"),
		"--rtcp-window-journal", journal, "--rtcp-window-state-dir", w2,
		"--evi-uid", strconv.Itoa(uid), "--evi-gid", strconv.Itoa(gid), "--db-schema", schema, "--db-url-file", dsnFile)
	if err := command.Start(); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- command.Wait() }()
	t.Cleanup(func() {
		_ = command.Process.Signal(syscall.SIGTERM)
		select {
		case err := <-done:
			if err != nil {
				t.Error(err)
			}
		case <-time.After(10 * time.Second):
			_ = command.Process.Kill()
			<-done
			t.Error("spool executable did not stop")
		}
	})

	table := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	var rows int
	for deadline := time.Now().Add(12 * time.Second); time.Now().Before(deadline); {
		cursor, cursorErr := loadJournalCursor(w2)
		if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&rows); err != nil {
			t.Fatal(err)
		}
		if rows == 8 && cursorErr == nil && cursor.Offset == int64(len(raw)) {
			break
		}
		select {
		case err := <-done:
			done <- err
			t.Fatalf("service stopped before persisting the journal: %v", err)
		case <-time.After(100 * time.Millisecond):
		}
	}
	cursor, err := loadJournalCursor(w2)
	if err != nil || cursor.Offset != int64(len(raw)) || rows != 8 {
		t.Fatalf("W2 ingest did not finish: rows=%d offset=%d want=%d: %v", rows, cursor.Offset, len(raw), err)
	}
	data, err := pool.Query(ctx, "SELECT record FROM "+table+" ORDER BY boot,logical_call,attempt,serial")
	if err != nil {
		t.Fatal(err)
	}
	records, err := pgx.CollectRows(data, pgx.RowTo[string])
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < len(records); i += 4 {
		var receipts []rtcpWindowReceipt
		for _, line := range records[i : i+4] {
			row, err := parseRTCPWindowLine([]byte(line), "fixture-node")
			if err != nil {
				t.Fatal(err)
			}
			receipts = append(receipts, row)
		}
		if windows, err := coalesceRTCPWindowReceipts(receipts); err != nil || len(windows) != 2 {
			t.Fatalf("durable rows did not compose two intervals: count=%d err=%v", len(windows), err)
		}
	}
	t.Logf("normal spool executable persisted %d W2 rows with cursor %d", rows, cursor.Offset)
}
