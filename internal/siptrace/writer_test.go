package siptrace

import (
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/netip"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

func TestPostgresCanceledAppendReleasesTrace(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	ctx, finish := context.WithTimeout(context.Background(), 20*time.Second)
	defer finish()
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil || config.ConnConfig.Database != "luminor_siptrace_test" {
		t.Fatal("expected disposable luminor_siptrace_test database")
	}
	config.MaxConns = 4
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := PostgresStore{Pool: pool}
	listener := netip.MustParseAddrPort("192.0.2.20:5060")
	event, err := decodeHEP(packetFor(initial, fixtureID, false), map[netip.AddrPort]bool{listener: true})
	if err != nil {
		t.Fatal(err)
	}
	event.ID = fmt.Sprintf("%x", sha256.Sum256([]byte(t.Name())))

	locker, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer locker.Rollback(ctx)
	var blocker int32
	if err := locker.QueryRow(ctx, "SELECT pg_backend_pid()").Scan(&blocker); err != nil {
		t.Fatal(err)
	}
	if _, err := locker.Exec(ctx, "LOCK TABLE luminor.sip_trace_message IN ACCESS EXCLUSIVE MODE"); err != nil {
		t.Fatal(err)
	}
	writeCtx, cancelWrite := context.WithCancel(ctx)
	defer cancelWrite()
	written := make(chan error, 1)
	go func() {
		_, err := store.Append(writeCtx, event)
		written <- err
	}()
	tick := time.NewTicker(10 * time.Millisecond)
	defer tick.Stop()
	for {
		var blocked bool
		err := pool.QueryRow(ctx, `SELECT EXISTS (
			SELECT 1 FROM pg_stat_activity WHERE datname = current_database()
			  AND wait_event_type = 'Lock' AND $1 = ANY(pg_blocking_pids(pid))
		)`, blocker).Scan(&blocked)
		if err != nil {
			t.Fatal(err)
		}
		if blocked {
			break
		}
		select {
		case err := <-written:
			t.Fatalf("append completed before reaching the held table lock: %v", err)
		case <-tick.C:
		case <-ctx.Done():
			t.Fatal(ctx.Err())
		}
	}
	cancelWrite()
	select {
	case err := <-written:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("append returned %v after cancellation", err)
		}
	case <-ctx.Done():
		t.Fatal(ctx.Err())
	}

	// The message table remains locked. A separate transaction can reclaim
	// the same trace key only if the canceled write released its transaction.
	probeCtx, finishProbe := context.WithTimeout(ctx, 3*time.Second)
	defer finishProbe()
	probe, err := pool.Begin(probeCtx)
	if err != nil {
		t.Fatal(err)
	}
	defer probe.Rollback(ctx)
	if _, err := probe.Exec(probeCtx, `INSERT INTO luminor.sip_trace (id,node,boot,first_us,last_us)
		VALUES ($1,$2,$3,$4,$4)`, event.ID, event.Node, event.Boot, event.ObservedUS); err != nil {
		t.Fatalf("canceled append retained trace row or lock: %v", err)
	}
	if err := probe.Rollback(probeCtx); err != nil {
		t.Fatal(err)
	}
	if err := locker.Rollback(ctx); err != nil {
		t.Fatal(err)
	}
	if outcome, err := store.Append(ctx, event); err != nil || outcome != Stored {
		t.Fatalf("append after cancel returned %q, %v", outcome, err)
	}
	var count int
	if err := pool.QueryRow(ctx, `SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id = $1`, event.ID).Scan(&count); err != nil || count != 1 {
		t.Fatalf("append after cancel recorded %d messages: %v", count, err)
	}
	if _, err := pool.Exec(ctx, `DELETE FROM luminor.sip_trace WHERE id = $1`, event.ID); err != nil {
		t.Fatal(err)
	}
}

func TestPostgresACKBeforeInviteSuccess(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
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
	listeners := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.20:5060"): true}
	tagged := strings.Replace(initial, "<sip:private-destination@example.invalid;tag=fake>", "<sip:private-destination@example.invalid>;tag=private-to", 1)
	success := strings.Replace(tagged, "INVITE sip:private-caller@example.invalid SIP/2.0", "SIP/2.0 200 OK", 1)
	ack := strings.NewReplacer("INVITE sip:", "ACK sip:", "42 INVITE", "42 ACK", "z9hG4bKprivate", "z9hG4bKack").Replace(tagged)
	for _, tc := range []struct {
		name              string
		leg               string
		outgoing, inOrder bool
		ackPayload        string
		sameDirection     bool
		ambiguous         bool
		wantUnknown       bool
		otherUnknown      bool
		expectRollback    bool
	}{
		{name: "ingress", leg: "ingress", ackPayload: ack},
		{name: "egress", leg: "egress", outgoing: true, ackPayload: ack},
		{name: "normal order", leg: "ingress", inOrder: true, ackPayload: ack},
		{name: "different dialog", ackPayload: strings.Replace(ack, "tag=private-to", "tag=other", 1), wantUnknown: true},
		{name: "different CSeq", ackPayload: strings.Replace(ack, "42 ACK", "43 ACK", 1), wantUnknown: true},
		{name: "same direction", ackPayload: ack, sameDirection: true, wantUnknown: true},
		{name: "ambiguous attempt", outgoing: true, ackPayload: ack, ambiguous: true, wantUnknown: true},
		{name: "other unknown remains", leg: "ingress", ackPayload: ack, otherUnknown: true},
		{name: "rollback without update", ackPayload: ack, expectRollback: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if tc.expectRollback && os.Getenv("LUMINOR_SIP_TRACE_TEST_ACK_UPDATE_DENIED") != "1" {
				t.Skip("requires a collector role without permission to update ACK metadata")
			}
			id := fmt.Sprintf("%x", sha256.Sum256([]byte(t.Name())))
			_, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace WHERE id=$1", id)
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() {
				if _, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace WHERE id=$1", id); err != nil {
					t.Error(err)
				}
			})
			identity := fixtureID[:len(fixtureID)-64] + id
			makeEvent := func(payload string, outgoing bool, offset int64) Event {
				t.Helper()
				event, err := decodeHEP(packetFor(payload, identity, outgoing), listeners)
				if err != nil {
					t.Fatal(err)
				}
				event.ObservedUS = 1_800_000_000_000_000 + offset
				return event
			}
			appendEvent := func(event Event) {
				t.Helper()
				if outcome, err := store.Append(ctx, event); err != nil || outcome != Stored {
					t.Fatalf("append: %s %v", outcome, err)
				}
			}
			readACK := func() (int64, int64, string, int, bool) {
				t.Helper()
				var row, observed int64
				var leg string
				var attempt int
				var partial bool
				err := pool.QueryRow(ctx, `SELECT m.id,m.observed_us,m.leg,COALESCE(m.attempt,0),t.partial
FROM luminor.sip_trace_message m JOIN luminor.sip_trace t ON t.id=m.trace_id
WHERE m.trace_id=$1 AND m.method='ACK'`, id).Scan(&row, &observed, &leg, &attempt, &partial)
				if err != nil {
					t.Fatal(err)
				}
				return row, observed, leg, attempt, partial
			}
			appendEvent(makeEvent(initial, tc.outgoing, 1))
			if tc.ambiguous {
				other := strings.ReplaceAll(initial, "z9hG4bKprivate", "z9hG4bKother")
				appendEvent(makeEvent(other, tc.outgoing, 1))
			}
			anchor := makeEvent(success, !tc.outgoing, 2)
			if tc.inOrder {
				appendEvent(anchor)
			}
			ackEvent := makeEvent(tc.ackPayload, tc.outgoing != tc.sameDirection, 3)
			appendEvent(ackEvent)
			row, observed, leg, _, partial := readACK()
			if tc.otherUnknown {
				bye := strings.NewReplacer("ACK sip:", "BYE sip:", "42 ACK", "43 BYE", "tag=private-to", "tag=other").Replace(ack)
				appendEvent(makeEvent(bye, false, 4))
			}
			if !tc.inOrder {
				if leg != "unknown" || !partial {
					t.Fatalf("ACK before 2xx: leg=%s partial=%t", leg, partial)
				}
				if tc.ambiguous {
					provisional := strings.NewReplacer("200 OK", "180 Ringing", "z9hG4bKprivate", "z9hG4bKother").Replace(success)
					appendEvent(makeEvent(provisional, !tc.outgoing, 1))
				}
				if tc.expectRollback {
					outcome, err := store.Append(ctx, anchor)
					pgErr, ok := err.(*pgconn.PgError)
					if outcome != "" || !ok || pgErr.Code != "42501" {
						t.Fatalf("append without UPDATE: %s %v", outcome, err)
					}
					gotRow, gotObserved, leg, attempt, partial := readACK()
					if gotRow != row || gotObserved != observed || leg != "unknown" || attempt != 0 || !partial {
						t.Fatalf("rollback changed ACK %d %d %s %d %t", gotRow, gotObserved, leg, attempt, partial)
					}
					var count int
					if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id=$1", id).Scan(&count); err != nil || count != 2 {
						t.Fatalf("rollback retained 2xx: messages=%d err=%v", count, err)
					}
					return
				}
				appendEvent(anchor)
			}
			wantLeg, wantAttempt := tc.leg, 0
			if tc.wantUnknown {
				wantLeg = "unknown"
			} else if tc.outgoing {
				wantAttempt = 1
			}
			gotRow, gotObserved, leg, attempt, partial := readACK()
			if gotRow != row || gotObserved != observed || leg != wantLeg || attempt != wantAttempt || partial != (tc.wantUnknown || tc.otherUnknown) {
				t.Fatalf("ACK after 2xx: row=%d observed=%d leg=%s attempt=%d partial=%t", gotRow, gotObserved, leg, attempt, partial)
			}
			var count int
			if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id=$1 AND method='ACK'", id).Scan(&count); err != nil || count != 1 {
				t.Fatalf("ACK count=%d err=%v", count, err)
			}
		})
	}
}

func TestPostgresInviteResponsesBeforeInitialRequest(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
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
	listeners := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.20:5060"): true}
	tagged := strings.Replace(initial, "<sip:private-destination@example.invalid;tag=fake>",
		"<sip:private-destination@example.invalid>;tag=target", 1)
	success := strings.Replace(tagged, "INVITE sip:private-caller@example.invalid SIP/2.0", "SIP/2.0 200 OK", 1)
	ringing := strings.Replace(success, "200 OK", "180 Ringing", 1)
	ack := strings.NewReplacer("INVITE sip:", "ACK sip:", "42 INVITE", "42 ACK", "z9hG4bKprivate", "z9hG4bKack").Replace(tagged)
	bye := strings.NewReplacer("INVITE sip:", "BYE sip:", "42 INVITE", "43 BYE", "z9hG4bKprivate", "z9hG4bKbye").Replace(tagged)
	for _, tc := range []struct {
		name                                             string
		outgoing, unrelated, conflicting, expectRollback bool
	}{
		{name: "ingress"},
		{name: "egress_second_attempt", outgoing: true},
		{name: "unrelated_responses_remain_partial", outgoing: true, unrelated: true},
		{name: "conflicting_dialog_stays_unknown", outgoing: true, conflicting: true},
		{name: "rollback_without_update", expectRollback: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if tc.expectRollback && os.Getenv("LUMINOR_SIP_TRACE_TEST_ACK_UPDATE_DENIED") != "1" {
				t.Skip("requires a collector role without permission to reconcile SIP message metadata")
			}
			id := fmt.Sprintf("%x", sha256.Sum256([]byte(t.Name())))
			t.Cleanup(func() {
				if _, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace WHERE id=$1", id); err != nil {
					t.Error(err)
				}
			})
			identity := fixtureID[:len(fixtureID)-64] + id
			appendEvent := func(payload string, outgoing bool, observationOffset int64) Event {
				t.Helper()
				event, err := decodeHEP(packetFor(payload, identity, outgoing), listeners)
				if err != nil {
					t.Fatal(err)
				}
				event.ObservedUS = 1_800_000_000_000_000 + observationOffset
				if outcome, err := store.Append(ctx, event); err != nil || outcome != Stored {
					t.Fatalf("append: %s %v", outcome, err)
				}
				return event
			}
			assertRow := func(event Event, wantLeg string, wantAttempt int, wantPartial bool) {
				t.Helper()
				var leg string
				var attempt int
				var partial bool
				err := pool.QueryRow(ctx, `SELECT m.leg,COALESCE(m.attempt,0),t.partial
FROM luminor.sip_trace_message m JOIN luminor.sip_trace t ON t.id=m.trace_id
WHERE m.trace_id=$1 AND m.observed_us=$2`, id, event.ObservedUS).Scan(&leg, &attempt, &partial)
				if err != nil || leg != wantLeg || attempt != wantAttempt || partial != wantPartial {
					t.Fatalf("%s offset %d: leg=%s attempt=%d partial=%t err=%v; want %s %d %t",
						event.Method, event.ObservedUS-1_800_000_000_000_000, leg, attempt, partial, err, wantLeg, wantAttempt, wantPartial)
				}
			}
			leg, attempt := "ingress", 0
			if tc.outgoing {
				first := appendEvent(strings.ReplaceAll(initial, "z9hG4bKprivate", "z9hG4bKfirst"), true, 1)
				assertRow(first, "egress", 1, false)
				leg, attempt = "egress", 2
			}
			provisional := appendEvent(ringing, !tc.outgoing, 5)
			answer := appendEvent(success, !tc.outgoing, 6)
			retransmission := appendEvent(success, !tc.outgoing, 8)
			earlyACK := appendEvent(ack, tc.outgoing, 7)
			assertRow(provisional, "unknown", 0, true)
			assertRow(answer, "unknown", 0, true)
			assertRow(retransmission, "unknown", 0, true)
			assertRow(earlyACK, "unknown", 0, true)
			var unrelated []Event
			if tc.unrelated {
				unrelated = append(unrelated,
					appendEvent(ringing, tc.outgoing, 9),
					appendEvent(strings.ReplaceAll(ringing, "z9hG4bKprivate", "z9hG4bKother"), !tc.outgoing, 10),
					appendEvent(strings.ReplaceAll(success, "42 INVITE", "43 INVITE"), !tc.outgoing, 11),
					appendEvent(bye, tc.outgoing, 12),
				)
			}
			if tc.conflicting {
				conflict := appendEvent(strings.ReplaceAll(ringing, "z9hG4bKprivate", "z9hG4bKfirst"), false, 13)
				assertRow(conflict, "egress", 1, true)
			}
			if tc.expectRollback {
				request, err := decodeHEP(packetFor(initial, identity, tc.outgoing), listeners)
				if err != nil {
					t.Fatal(err)
				}
				outcome, err := store.Append(ctx, request)
				pgErr, ok := err.(*pgconn.PgError)
				if outcome != "" || !ok || pgErr.Code != "42501" {
					t.Fatalf("append without UPDATE: %s %v", outcome, err)
				}
				var count int
				if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id=$1", id).Scan(&count); err != nil || count != 4 {
					t.Fatalf("rollback retained initial INVITE: messages=%d err=%v", count, err)
				}
				assertRow(answer, "unknown", 0, true)
				assertRow(earlyACK, "unknown", 0, true)
				return
			}
			request := appendEvent(initial, tc.outgoing, 4)
			partial := tc.unrelated || tc.conflicting
			assertRow(request, leg, attempt, partial)
			if tc.conflicting {
				leg, attempt = "unknown", 0
			}
			assertRow(provisional, leg, attempt, partial)
			assertRow(answer, leg, attempt, partial)
			assertRow(retransmission, leg, attempt, partial)
			assertRow(earlyACK, leg, attempt, partial)
			for _, event := range unrelated {
				assertRow(event, "unknown", 0, true)
			}
			if !tc.conflicting {
				assertRow(appendEvent(bye, tc.outgoing, 14), leg, attempt, partial)
			}
		})
	}
}

func TestPostgresNon2xxACKBeforeInitialInvite(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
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
	listeners := map[netip.AddrPort]bool{netip.MustParseAddrPort("192.0.2.20:5060"): true}
	tagged := strings.Replace(initial, "<sip:private-destination@example.invalid;tag=fake>",
		"<sip:private-destination@example.invalid>;tag=target", 1)
	unavailable := strings.Replace(tagged, "INVITE sip:private-caller@example.invalid SIP/2.0", "SIP/2.0 503 Service Unavailable", 1)
	ack := strings.NewReplacer("INVITE sip:", "ACK sip:", "42 INVITE", "42 ACK").Replace(tagged)
	for _, tc := range []struct {
		name           string
		outgoing       bool
		response       string
		ack            string
		invertACK      bool
		confirmedFinal bool
		responseLast   bool
		wantUnknown    bool
	}{
		{name: "ingress", response: unavailable, ack: ack},
		{name: "egress_503_ack_invite", outgoing: true, response: unavailable, ack: ack},
		{name: "egress_ack_invite_503", outgoing: true, response: unavailable, ack: ack, responseLast: true},
		{name: "egress_ack_invite_180_stays_unknown", outgoing: true, response: strings.Replace(unavailable, "503 Service Unavailable", "180 Ringing", 1), ack: ack, responseLast: true, wantUnknown: true},
		{name: "confirmed_503", outgoing: true, response: unavailable, ack: ack, confirmedFinal: true},
		{name: "without_final", outgoing: true, response: strings.Replace(unavailable, "503 Service Unavailable", "180 Ringing", 1), ack: ack, wantUnknown: true},
		{name: "only_200", outgoing: true, response: strings.Replace(unavailable, "503 Service Unavailable", "200 OK", 1), ack: ack, wantUnknown: true},
		{name: "other_branch", outgoing: true, response: unavailable, ack: strings.Replace(ack, "z9hG4bKprivate", "z9hG4bKother", 1), wantUnknown: true},
		{name: "other_dialog", outgoing: true, response: unavailable, ack: strings.Replace(ack, "tag=target", "tag=other", 1), wantUnknown: true},
		{name: "other_direction", outgoing: true, response: unavailable, ack: ack, invertACK: true, wantUnknown: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			id := fmt.Sprintf("%x", sha256.Sum256([]byte(t.Name())))
			t.Cleanup(func() {
				if _, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace WHERE id=$1", id); err != nil {
					t.Error(err)
				}
			})
			storeEvent := func(payload string, outgoing bool, stamp int64) {
				t.Helper()
				identity := fixtureID[:len(fixtureID)-64] + id
				event, err := decodeHEP(packetFor(payload, identity, outgoing), listeners)
				if err != nil {
					t.Fatal(err)
				}
				event.ObservedUS = stamp
				if outcome, err := store.Append(ctx, event); err != nil || outcome != Stored {
					t.Fatalf("append: %s %v", outcome, err)
				}
			}
			checkRow := func(stamp int64, wantLeg string, wantAttempt int, wantPartial bool) {
				t.Helper()
				var leg string
				var attempt int
				var partial bool
				err := pool.QueryRow(ctx, `SELECT m.leg,COALESCE(m.attempt,0),t.partial
FROM luminor.sip_trace_message m JOIN luminor.sip_trace t ON t.id=m.trace_id
WHERE m.trace_id=$1 AND m.observed_us=$2`, id, stamp).Scan(&leg, &attempt, &partial)
				if err != nil || leg != wantLeg || attempt != wantAttempt || partial != wantPartial {
					t.Fatalf("message %d: leg=%s attempt=%d partial=%t err=%v; want %s %d %t",
						stamp, leg, attempt, partial, err, wantLeg, wantAttempt, wantPartial)
				}
			}
			leg, attempt := "ingress", 0
			if tc.outgoing {
				leg, attempt = "egress", 1
			}
			switch {
			case tc.responseLast:
				storeEvent(tc.ack, tc.outgoing, 5)
				checkRow(5, "unknown", 0, true)
				storeEvent(initial, tc.outgoing, 3)
				checkRow(3, leg, attempt, true)
				checkRow(5, "unknown", 0, true)
				storeEvent(tc.response, !tc.outgoing, 4)
			case tc.confirmedFinal:
				storeEvent(tc.ack, tc.outgoing, 5)
				// A known provisional response from the same dialog can give the
				// final a route before its own INVITE transaction arrives.
				storeEvent(strings.Replace(initial, "z9hG4bKprivate", "z9hG4bKfirst", 1), tc.outgoing, 1)
				firstRinging := strings.NewReplacer("503 Service Unavailable", "180 Ringing", "z9hG4bKprivate", "z9hG4bKfirst").Replace(unavailable)
				storeEvent(firstRinging, !tc.outgoing, 2)
				storeEvent(tc.response, !tc.outgoing, 4)
				checkRow(4, leg, attempt, false)
				checkRow(5, leg, attempt, false)
				storeEvent(initial, tc.outgoing, 3)
			default:
				storeEvent(tc.response, !tc.outgoing, 4)
				storeEvent(tc.ack, tc.outgoing != tc.invertACK, 5)
				checkRow(4, "unknown", 0, true)
				checkRow(5, "unknown", 0, true)
				storeEvent(initial, tc.outgoing, 3)
			}
			checkRow(3, leg, attempt, tc.wantUnknown)
			checkRow(4, leg, attempt, tc.wantUnknown)
			if tc.wantUnknown {
				leg, attempt = "unknown", 0
			}
			checkRow(5, leg, attempt, tc.wantUnknown)
		})
	}
}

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
	egress.Diagnostic = &DiagnosticMetadata{Transport: "udp", SIPBytes: int32(len(initial))}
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
	var ordinary, enriched int
	err = pool.QueryRow(ctx, `SELECT
    count(*) FILTER (WHERE diagnostic_transport IS NULL AND diagnostic_sip_bytes IS NULL),
    count(*) FILTER (WHERE diagnostic_transport = 'udp' AND diagnostic_sip_bytes = $2)
FROM luminor.sip_trace_message WHERE trace_id=$1`, entry.ID, len(initial)).Scan(&ordinary, &enriched)
	if err != nil || ordinary != 5 || enriched != 1 {
		t.Fatalf("unexpected diagnostic persistence: standard=%d enriched=%d err=%v", ordinary, enriched, err)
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

func TestPostgresCaptureGap(t *testing.T) {
	dsn := os.Getenv("LUMINOR_SIP_TRACE_TEST_DSN")
	if dsn == "" {
		t.Skip("dedicated SIP trace PostgreSQL test database not configured")
	}
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil || config.ConnConfig.Database != "luminor_siptrace_test" {
		t.Fatal("expected disposable luminor_siptrace_test database")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	store := PostgresStore{Pool: pool}
	traceID := func(suffix string) string {
		return fmt.Sprintf("%x", sha256.Sum256([]byte(t.Name()+suffix)))
	}
	gap := CaptureGap{Node: "lab-a", Boot: strings.Repeat("0", 32), ID: traceID("-main")}
	neighbor := CaptureGap{Node: "lab-b", Boot: strings.Repeat("1", 32), ID: traceID("-neighbor")}
	expired := CaptureGap{Node: gap.Node, Boot: gap.Boot, ID: traceID("-expired")}
	missing := CaptureGap{Node: gap.Node, Boot: gap.Boot, ID: traceID("-missing")}
	ids := []string{gap.ID, neighbor.ID, expired.ID, missing.ID}
	defer func() {
		if _, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace_expired WHERE id = ANY($1::text[])", ids); err != nil {
			t.Error(err)
		}
		if _, err := pool.Exec(ctx, "DELETE FROM luminor.sip_trace WHERE id = ANY($1::text[])", ids); err != nil {
			t.Error(err)
		}
	}()

	for _, current := range []CaptureGap{gap, neighbor} {
		if _, err := pool.Exec(ctx, `
INSERT INTO luminor.sip_trace(id,node,boot,first_us,last_us) VALUES ($1,$2,$3,100,200)`,
			current.ID, current.Node, current.Boot); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := pool.Exec(ctx, `
INSERT INTO luminor.sip_trace_expired(id,expired_us) VALUES ($1,300)`, expired.ID); err != nil {
		t.Fatal(err)
	}

	if err := store.MarkCaptureGaps(ctx, []CaptureGap{
		{Node: neighbor.Node, Boot: gap.Boot, ID: gap.ID},
		{Node: gap.Node, Boot: neighbor.Boot, ID: gap.ID},
		{Node: gap.Node, Boot: neighbor.Boot, ID: neighbor.ID},
		{Node: neighbor.Node, Boot: gap.Boot, ID: neighbor.ID},
		missing,
		expired,
	}); err != nil {
		t.Fatal(err)
	}
	check := func(id string, want bool) string {
		t.Helper()
		var partial, captureGap bool
		var first, last int64
		var version string
		if err := pool.QueryRow(ctx, `
SELECT partial, capture_gap, first_us, last_us, xmin::text FROM luminor.sip_trace WHERE id = $1`,
			id).Scan(&partial, &captureGap, &first, &last, &version); err != nil {
			t.Fatal(err)
		}
		if partial != want || captureGap != want || first != 100 || last != 200 {
			t.Fatalf("partial=%v, capture_gap=%v, first_us=%d, last_us=%d, want flags=%v and unchanged retention",
				partial, captureGap, first, last, want)
		}
		return version
	}
	check(gap.ID, false)
	check(neighbor.ID, false)
	if err := store.MarkCaptureGaps(ctx, []CaptureGap{gap, gap, expired}); err != nil {
		t.Fatal(err)
	}
	markedVersion := check(gap.ID, true)
	if err := store.MarkCaptureGaps(ctx, []CaptureGap{gap}); err != nil {
		t.Fatal(err)
	}
	if check(gap.ID, true) != markedVersion {
		t.Fatal("repeated capture gap rewrote the row")
	}

	// Simulate the SQL used by a legacy writer to clear a reconciled partial flag.
	if _, err := pool.Exec(ctx, "UPDATE luminor.sip_trace SET partial = false WHERE id = $1", gap.ID); err != nil {
		t.Fatal(err)
	}
	check(gap.ID, true)
	if _, err := pool.Exec(ctx, "UPDATE luminor.sip_trace SET capture_gap = false WHERE id = $1", gap.ID); err != nil {
		t.Fatal(err)
	}
	check(gap.ID, true)
	check(neighbor.ID, false)
	var absentRows int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.sip_trace WHERE id IN ($1,$2)",
		expired.ID, missing.ID).Scan(&absentRows); err != nil {
		t.Fatal(err)
	}
	if absentRows != 0 {
		t.Fatalf("created %d traces while marking missing/tombstoned identities", absentRows)
	}
	var tombstones int
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM luminor.sip_trace_expired WHERE id = $1 AND expired_us = 300",
		expired.ID).Scan(&tombstones); err != nil {
		t.Fatal(err)
	}
	if tombstones != 1 {
		t.Fatal("marking a capture gap modified the tombstone")
	}
}
