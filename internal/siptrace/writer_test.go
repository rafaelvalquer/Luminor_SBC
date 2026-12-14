package siptrace

import (
	"context"
	"fmt"
	"net/netip"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresClassificationRetentionAndBounds(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil || config.ConnConfig.Database != "luminor_siptrace_test" {
		t.Fatal("expected disposable luminor_siptrace_test database")
	}
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := PostgresStore{Pool: pool}
	now := time.Now()
	listener := netip.MustParseAddrPort("192.0.2.20:5060")
	makeEvent := func(sip, nodeOrID string, outgoing bool) Event {
		event, err := decodeHEP(packetFor(sip, nodeOrID, outgoing), map[netip.AddrPort]bool{listener: true})
		if err != nil {
			t.Fatal(err)
		}
		return event
	}
	appendEvent := func(event Event, want Outcome) {
		t.Helper()
		if result, err := store.Append(ctx, event); err != nil || result != want {
			t.Fatalf("append: %s %v; want %s", result, err, want)
		}
	}
	entry := makeEvent(initial, fixtureID, false)
	appendEvent(entry, Stored)
	egress := makeEvent(strings.Replace(initial, "z9hG4bKprivate", "z9hG4bKegress-1", 1), fixtureID, true)
	appendEvent(egress, Stored)
	appendEvent(egress, Stored)
	second := makeEvent(strings.Replace(initial, "z9hG4bKprivate", "z9hG4bKegress-2", 1), fixtureID, true)
	appendEvent(second, Stored)
	response := strings.Replace(initial, "INVITE sip:private-caller@example.invalid SIP/2.0", "SIP/2.0 200 OK", 1)
	response = strings.Replace(response, "z9hG4bKprivate", "z9hG4bKegress-2", 1)
	response = strings.Replace(response, "<sip:private-destination@example.invalid;tag=fake>", "<sip:private-destination@example.invalid>;tag=private-to", 1)
	appendEvent(makeEvent(response, fixtureID, false), Stored)
	unknown := makeEvent(strings.Replace(response, "z9hG4bKegress-2", "z9hG4bKuncaptured", 1), fixtureID, false)
	unknown.DialogKey = nil
	appendEvent(unknown, Stored)
	conflicting := entry
	conflicting.Node = "another-node"
	appendEvent(conflicting, IdentityReject)
	var labels []string
	var partial bool
	err = pool.QueryRow(ctx, `SELECT
array_agg(m.leg || CASE WHEN m.attempt IS NOT NULL THEN m.attempt::text ELSE '' END ORDER BY m.id), t.partial
FROM luminor.sip_trace t JOIN luminor.sip_trace_message m ON m.trace_id=t.id WHERE t.id=$1 GROUP BY t.id`, entry.ID).Scan(&labels, &partial)
	if err != nil || strings.Join(labels, ",") != "ingress,egress1,egress1,egress2,egress2,unknown" || !partial {
		t.Fatalf("incorrect routing projection %v partial=%v err=%v", labels, partial, err)
	}
	_, err = pool.Exec(ctx, `INSERT INTO luminor.sip_trace_message (trace_id, observed_us, leg, direction, method, cseq, transaction_key)
SELECT $1,$2,'ingress','in','INVITE',0,$3 FROM generate_series(1, $4::int)`, entry.ID, entry.ObservedUS,
		entry.TransactionKey[:], maxTraceMessages-len(labels))
	if err != nil {
		t.Fatal(err)
	}
	appendEvent(entry, TraceLimit)
	if removed, err := store.Prune(ctx, now.Add(25*time.Hour), 24*time.Hour); err != nil || removed != 1 {
		t.Fatalf("prune removed=%d err=%v", removed, err)
	}
	appendEvent(entry, IdentityReject)
	var remaining, markers int
	err = pool.QueryRow(ctx, `SELECT (SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id=$1),
    (SELECT count(*) FROM luminor.sip_trace_expired WHERE id=$1)`, entry.ID).Scan(&remaining, &markers)
	if err != nil || remaining != 0 || markers != 1 {
		t.Fatalf("retention messages=%d markers=%d err=%v", remaining, markers, err)
	}
	if _, err := store.Prune(ctx, now.Add(50*time.Hour), 24*time.Hour); err != nil {
		t.Fatal(err)
	}
	err = pool.QueryRow(ctx, `SELECT count(*) FROM luminor.sip_trace_expired WHERE id=$1`, entry.ID).Scan(&markers)
	if err != nil || markers != 0 {
		t.Fatalf("retention marker remained: %d %v", markers, err)
	}
	appendEvent(entry, Stored)
	pruning, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer pruning.Rollback(ctx)
	if _, err := pruning.Exec(ctx, `DELETE FROM luminor.sip_trace WHERE id=$1`, entry.ID); err != nil {
		t.Fatal(err)
	}
	if _, err := pruning.Exec(ctx, `INSERT INTO luminor.sip_trace_expired (id, expired_us) VALUES ($1,$2)`, entry.ID, now.UnixMicro()); err != nil {
		t.Fatal(err)
	}
	finished := make(chan error, 1)
	go func() {
		outcome, err := store.Append(ctx, entry)
		if err == nil && outcome != IdentityReject {
			err = fmt.Errorf("expired trace append returned %s", outcome)
		}
		finished <- err
	}()
	for {
		var waiting bool
		if err := pool.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM pg_stat_activity
			WHERE datname=current_database() AND wait_event_type='Lock'
			AND position('INSERT INTO luminor.sip_trace AS t' in query)>0)`).Scan(&waiting); err != nil {
			t.Fatal(err)
		}
		if waiting {
			break
		}
		select {
		case err := <-finished:
			t.Fatalf("append completed before the prune committed: %v", err)
		case <-time.After(10 * time.Millisecond):
		}
	}
	if err := pruning.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	if err := <-finished; err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `DELETE FROM luminor.sip_trace_expired WHERE id=$1`, entry.ID); err != nil {
		t.Fatal(err)
	}
}
