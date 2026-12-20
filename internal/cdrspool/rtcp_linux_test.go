//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func rtcpPostgresProof(t *testing.T) (context.Context, *pgxpool.Pool, string) {
	t.Helper()
	ctx, pool, schema := postgresExample(t)
	for _, name := range []string{"00016_call_media_attempt.sql", "00017_call_media_rtcp_observation.sql"} {
		migration, err := os.ReadFile(filepath.Join("..", "..", "database", "migrations", name))
		if err != nil {
			t.Fatal(err)
		}
		up, _, _ := strings.Cut(string(migration), "-- +goose Down")
		up = strings.ReplaceAll(up, "luminor.", pgx.Identifier{schema}.Sanitize()+".")
		if _, err := pool.Exec(ctx, up); err != nil {
			t.Fatal(err)
		}
	}
	var writerExists bool
	if err := pool.QueryRow(ctx, "SELECT EXISTS (SELECT FROM pg_roles WHERE rolname='luminor_cdr_writer')").
		Scan(&writerExists); err != nil {
		t.Fatal(err)
	}
	if writerExists {
		table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
		var selectAllowed, insertAllowed, updateAllowed, deleteAllowed bool
		if err := pool.QueryRow(ctx, "SELECT has_table_privilege('luminor_cdr_writer',$1,'SELECT'),"+
			" has_table_privilege('luminor_cdr_writer',$1,'INSERT'),"+
			" has_table_privilege('luminor_cdr_writer',$1,'UPDATE'),"+
			" has_table_privilege('luminor_cdr_writer',$1,'DELETE')", table).
			Scan(&selectAllowed, &insertAllowed, &updateAllowed, &deleteAllowed); err != nil ||
			!selectAllowed || !insertAllowed || updateAllowed || deleteAllowed {
			t.Fatalf("unexpected history privileges for the CDR writer: %v", err)
		}
	}
	return ctx, pool, schema
}

func rtcpWriterProof(t *testing.T, ctx context.Context, pool *pgxpool.Pool, schema string) *pgxpool.Pool {
	t.Helper()
	var roleExists bool
	if err := pool.QueryRow(ctx, "SELECT EXISTS (SELECT FROM pg_roles WHERE rolname='luminor_cdr_writer')").Scan(&roleExists); err != nil {
		t.Fatal(err)
	}
	config := pool.Config()
	config.ConnConfig.RuntimeParams["application_name"] = "luminor-rtcp-proof-writer"
	if roleExists {
		if _, err := pool.Exec(ctx, "GRANT USAGE ON SCHEMA "+pgx.Identifier{schema}.Sanitize()+" TO luminor_cdr_writer"); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, "GRANT SELECT ON "+pgx.Identifier{schema, "cdr_milestone"}.Sanitize()+" TO luminor_cdr_writer"); err != nil {
			t.Fatal(err)
		}
		config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
			_, err := conn.Exec(ctx, "SET ROLE luminor_cdr_writer")
			return err
		}
	}
	writer, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(writer.Close)
	return writer
}

func insertRTCPParent(t *testing.T, ctx context.Context, pool *pgxpool.Pool, schema string,
	ref mediatrace.RTCPAttemptRef, session [32]byte,
) {
	t.Helper()
	table := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	_, err := pool.Exec(ctx, "INSERT INTO "+table+
		" (node,boot,logical_call,attempt,observed_us,facts) VALUES ($1,$2,$3,$4,253402300799999999,jsonb_strip_nulls(jsonb_build_object('ng_session_sha256',$5::text,'ng_branch',nullif($6::text,'')))) ON CONFLICT DO NOTHING",
		ref.Node, hex.EncodeToString(ref.Boot[:]), hex.EncodeToString(ref.LogicalCall[:]),
		int64(ref.Attempt), hex.EncodeToString(session[:]), ref.NGBranch)
	if err != nil {
		t.Fatal(err)
	}
}

func TestPostgresRTCPV3RequiresTerminalSIP(t *testing.T) {
	t.Run("logical call loss", func(t *testing.T) {
		checkRTCPV3SIPOutcome(t, "", 0)
	})
	t.Run("egress attempt loss", func(t *testing.T) {
		checkRTCPV3SIPOutcome(t, eviEgressLeg, 2)
	})
}

func checkRTCPV3SIPOutcome(t *testing.T, lossLeg string, lossAttempt uint32) {
	t.Helper()
	ctx, pool, schema := rtcpPostgresProof(t)
	ref := mediatrace.RTCPAttemptRef{Node: "fixture-node", Boot: [16]byte{1}, LogicalCall: [32]byte{2},
		Attempt: 2, Leg: mediatrace.RTCPIngress}
	session := sha256.Sum256([]byte("terminal-cdr-rtcp"))
	path := mediatrace.RTCPMonologuePath{Generation: [16]byte{3}, Epoch: 4, CreatedUS: 1, Source: 0, Destination: 1}
	binding, err := mediatrace.NewRTCPMonologueInterval(ref, 271, session, path, 10, 20)
	if err != nil {
		t.Fatal(err)
	}
	insertRTCPParent(t, ctx, pool, schema, ref, session)
	observation := mediatrace.RTCPObservation{ObservedUS: 15, CaptureID: 271, SessionKey: session, ReporterSSRC: 8, Path: &path}
	deliver := RTCPObservationSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	history := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	assertDelivery := func(want error, count int) {
		t.Helper()
		if err := deliver(ctx, observation, []mediatrace.RTCPAttemptInterval{binding}); !errors.Is(err, want) {
			t.Fatalf("delivered RTCP with %v, want %v", err, want)
		}
		var rows int
		if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+history).Scan(&rows); err != nil || rows != count {
			t.Fatalf("history size %d, want %d: %v", rows, count, err)
		}
	}
	cdr := PostgresSink(pool, schema)
	save := func(sequence uint64, kind string, seconds int, leg string, attempt uint32, code int16) {
		t.Helper()
		event := observedExample(t, sequence, kind, seconds, leg, attempt, code)
		event.Identity.Node = ref.Node
		event.Identity.Boot = hex.EncodeToString(ref.Boot[:])
		event.Identity.Call = hex.EncodeToString(ref.LogicalCall[:])
		if err := cdr(ctx, event); err != nil {
			t.Fatal(err)
		}
	}
	assertDelivery(ErrRTCPParentUnverified, 0)
	save(1, cdrEnded, 8, eviEgressLeg, 1, 200)
	save(2, cdrEnded, 9, "", 0, 200)
	save(3, cdrAnswered, 10, eviEgressLeg, ref.Attempt, 200)
	assertDelivery(ErrRTCPParentUnverified, 0)
	save(4, cdrEnded, 11, eviEgressLeg, ref.Attempt, 503)
	assertDelivery(ErrRTCPParentUnverified, 0)
	// Replaying an earlier projected event may correct the terminal result.
	save(5, cdrEnded, 7, eviEgressLeg, ref.Attempt, 200)
	save(6, cdrObservationLost, 12, eviEgressLeg, 1, 0)
	assertDelivery(nil, 1)
	assertDelivery(nil, 1)
	// A later loss also prevents ACK on a previously written report.
	save(7, cdrObservationLost, 13, lossLeg, lossAttempt, 0)
	assertDelivery(ErrRTCPParentUnverified, 1)
	observation.ObservedUS++
	assertDelivery(ErrRTCPParentUnverified, 1)
}

func TestPostgresRTCPObservationIdentity(t *testing.T) {
	ctx, pool, schema := rtcpPostgresProof(t)
	source := netip.MustParseAddrPort("192.0.2.10:20001")
	relay := netip.MustParseAddrPort("192.0.2.20:20003")
	session := sha256.Sum256([]byte("synthetic-rtcp-session"))
	ref := mediatrace.RTCPAttemptRef{Node: "fixture-node", Boot: [16]byte{1}, LogicalCall: [32]byte{2},
		Attempt: 2, Leg: mediatrace.RTCPIngress}
	binding, err := mediatrace.NewRTCPAttemptInterval(ref, 271, session, source, relay, 1, 20)
	if err != nil {
		t.Fatal(err)
	}
	observation := mediatrace.RTCPObservation{
		ObservedUS: 15, CaptureID: 271, SessionKey: session, ReporterSSRC: 8,
		SourceKey:      sha256.Sum256(append(session[:], source.String()...)),
		DestinationKey: sha256.Sum256(append(session[:], relay.String()...)),
		Sender:         &mediatrace.RTCPSender{NTPFraction: 2147483648},
		Reports:        []mediatrace.RTCPReport{{SourceSSRC: 2, JitterTicks: 160, CumulativeLoss: -1}, {SourceSSRC: 3}},
	}
	deliver := RTCPObservationSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	intervals := []mediatrace.RTCPAttemptInterval{binding}
	if err := deliver(ctx, observation, nil); !errors.Is(err, mediatrace.ErrRTCPUnmatched) {
		t.Fatalf("missing binding = %v", err)
	}
	if err := deliver(ctx, observation, intervals); !errors.Is(err, ErrRTCPParentUnverified) {
		t.Fatalf("missing parent = %v", err)
	}
	insertRTCPParent(t, ctx, pool, schema, ref, sha256.Sum256([]byte("wrong session")))
	if err := deliver(ctx, observation, intervals); !errors.Is(err, ErrRTCPParentUnverified) {
		t.Fatalf("mismatched parent = %v", err)
	}
	history := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	parent := pgx.Identifier{schema, "call_media_attempt"}.Sanitize()
	if _, err := pool.Exec(ctx, "DELETE FROM "+parent); err != nil {
		t.Fatal(err)
	}
	insertRTCPParent(t, ctx, pool, schema, ref, session)
	parallel := make(chan error, 4)
	for range cap(parallel) {
		go func() { parallel <- deliver(ctx, observation, intervals) }()
	}
	for range cap(parallel) {
		if err := <-parallel; err != nil {
			t.Fatal(err)
		}
	}
	conflicting := observation
	conflicting.Reports = append([]mediatrace.RTCPReport(nil), observation.Reports...)
	conflicting.Reports[0].JitterTicks++
	if err := deliver(ctx, conflicting, intervals); !errors.Is(err, ErrConflict) {
		t.Fatalf("divergent retry = %v", err)
	}
	var rows, loss, jitter, blocks, capture int
	if err := pool.QueryRow(ctx, "SELECT count(*), min((facts#>>'{reports,0,cumulative_loss}')::int),"+
		" min((facts#>>'{reports,0,jitter_ticks}')::int), min(jsonb_array_length(facts->'reports')), min(capture_id) FROM "+history).
		Scan(&rows, &loss, &jitter, &blocks, &capture); err != nil ||
		rows != 1 || loss != -1 || jitter != 160 || blocks != 2 || capture != 271 {
		t.Fatalf("stored RTCP report was changed or incomplete: %v", err)
	}
	deletion, err := pool.Begin(ctx)
	if err != nil {
		t.Fatal(err)
	}
	defer deletion.Rollback(ctx)
	if _, err := deletion.Exec(ctx, "DELETE FROM "+parent); err != nil {
		t.Fatal(err)
	}
	next := observation
	next.ObservedUS++
	result := make(chan error, 1)
	go func() { result <- deliver(ctx, next, intervals) }()
	deadline := time.Now().Add(4 * time.Second)
	waiting := false
	for !waiting && time.Now().Before(deadline) {
		if err := pool.QueryRow(ctx, "SELECT EXISTS (SELECT FROM pg_stat_activity"+
			" WHERE application_name='luminor-rtcp-proof-writer' AND wait_event_type='Lock')").Scan(&waiting); err != nil {
			t.Fatal(err)
		}
		if !waiting {
			time.Sleep(10 * time.Millisecond)
		}
	}
	if !waiting {
		t.Fatal("writer did not reach the foreign key lock while the parent deletion was uncommitted")
	}
	if err := deletion.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	if err := <-result; !errors.Is(err, ErrRTCPParentUnverified) {
		t.Fatalf("parent removed concurrently: %v", err)
	}
	if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+history).Scan(&rows); err != nil || rows != 0 {
		t.Fatalf("parent removal left historical rows: %v", err)
	}
}

func TestPostgresRTCPObservationFromCapture(t *testing.T) {
	directory := os.Getenv("LUMINOR_RTCP_HEP_ATTEMPT_DIR")
	if directory == "" {
		t.Skip("requires the verified SIP/NG and HEP replay artifacts")
	}
	ctx, pool, schema := rtcpPostgresProof(t)
	var rows []struct {
		Node, Generation, Session, Source, Relay, Leg string
		LogicalCall                                   string `json:"logical_call"`
		Attempt                                       uint32
		CaptureID                                     uint32 `json:"capture_id"`
		StartUS                                       int64  `json:"start_us"`
		EndUS                                         int64  `json:"end_us"`
	}
	manifest, err := os.ReadFile(filepath.Join(directory, "attempts.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(manifest, &rows); err != nil || len(rows) != 4 {
		t.Fatalf("invalid manifest: %v", err)
	}
	intervals := make([]mediatrace.RTCPAttemptInterval, 0, len(rows))
	windows := make(map[[32]byte][]rtcpAdmissionWindow)
	decode := func(out []byte, value string) {
		t.Helper()
		if len(value) != 2*len(out) {
			t.Fatal("invalid digest length")
		}
		if _, err := hex.Decode(out, []byte(value)); err != nil {
			t.Fatal("invalid digest")
		}
	}
	for _, row := range rows {
		ref := mediatrace.RTCPAttemptRef{Node: row.Node, Attempt: row.Attempt}
		switch row.Leg {
		case "ingress":
			ref.Leg = mediatrace.RTCPIngress
		case "egress":
			ref.Leg = mediatrace.RTCPEgress
		default:
			t.Fatal("invalid leg in interval manifest")
		}
		var session [32]byte
		decode(ref.Boot[:], row.Generation)
		decode(ref.LogicalCall[:], row.LogicalCall)
		decode(session[:], row.Session)
		entry, err := mediatrace.NewRTCPAttemptInterval(ref, row.CaptureID, session, netip.MustParseAddrPort(row.Source),
			netip.MustParseAddrPort(row.Relay), row.StartUS, row.EndUS)
		if err != nil {
			t.Fatal(err)
		}
		intervals = append(intervals, entry)
		windows[session] = append(windows[session], rtcpAdmissionWindow{
			Session: row.Session, Boot: row.Generation, LogicalCall: row.LogicalCall,
			Attempt: row.Attempt, Leg: row.Leg, Source: row.Source, Relay: row.Relay, StartUS: row.StartUS, EndUS: row.EndUS,
		})
		insertRTCPParent(t, ctx, pool, schema, ref, session)
	}
	capture, err := os.ReadFile(filepath.Join(directory, "switch.hex"))
	if err != nil {
		t.Fatal(err)
	}
	deliver := RTCPObservationSink(rtcpWriterProof(t, ctx, pool, schema), schema)
	var path string
	if binary := os.Getenv("LUMINOR_LAB_RTCP_ADMISSION_BINARY"); binary != "" {
		path = rtcpAdmissionCommandProof(t, binary, schema)
	} else {
		path, _, _ = rtcpAdmissionProof(t, ctx, deliver)
	}
	direct, err := os.ReadFile(filepath.Join(directory, "cq.hex"))
	if err != nil {
		t.Fatal(err)
	}
	ignored := 0
	for _, raw := range strings.Fields(string(direct)) {
		packet, err := hex.DecodeString(raw)
		if err != nil {
			t.Fatal(err)
		}
		observation, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil {
			t.Fatal(err)
		}
		if observation != nil {
			continue
		}
		frame, err := json.Marshal(rtcpAdmissionRequest{Version: 1, Packet: packet, Intervals: &[]rtcpAdmissionWindow{}})
		if err != nil {
			t.Fatal(err)
		}
		if reply := rtcpExchange(t, path, frame, nil, false); reply != rtcpIgnored {
			t.Fatalf("SDES result: %q", reply)
		}
		ignored++
	}
	if ignored != 1 {
		t.Fatal("expected precisely one synthetic SDES datagram")
	}
	for pass := range 2 {
		for index, raw := range strings.Fields(string(capture)) {
			packet, err := hex.DecodeString(raw)
			if err != nil {
				t.Fatal(err)
			}
			event, err := mediatrace.DecodeRTCPHEP(packet, 271)
			if err != nil || event == nil {
				t.Fatalf("unexpected capture decode: %v", err)
			}
			if pass == 0 {
				candidateWindows := windows[event.SessionKey]
				request := rtcpAdmissionRequest{Version: 1, Packet: packet, Intervals: &candidateWindows}
				frame, err := json.Marshal(request)
				if err != nil {
					t.Fatal(err)
				}
				if index == 0 {
					verifyRTCPAdmissionCancellation(t, frame)
					retrySocket, _, _ := rtcpAdmissionProof(t, ctx,
						func(context.Context, mediatrace.RTCPObservation, []mediatrace.RTCPAttemptInterval) error {
							return ErrRTCPParentUnverified
						})
					if reply := rtcpExchange(t, retrySocket, frame, nil, false); reply != rtcpRetry {
						t.Fatalf("unverified parent result: %q", reply)
					}
					wrong := request
					wrongWindows := append([]rtcpAdmissionWindow(nil), (*request.Intervals)...)
					wrong.Intervals = &wrongWindows
					wrongWindows[0].Session = strings.Repeat("0", 64)
					wrongFrame, err := json.Marshal(wrong)
					if err != nil {
						t.Fatal(err)
					}
					if reply := rtcpExchange(t, path, wrongFrame, nil, false); reply != rtcpRejected {
						t.Fatalf("foreign interval session result: %q", reply)
					}
					file, err := os.Open("/dev/null")
					if err != nil {
						t.Fatal(err)
					}
					defer file.Close()
					if reply := rtcpExchange(t, path, frame, syscall.UnixRights(int(file.Fd())), false); reply != rtcpRejected {
						t.Fatalf("valid frame with ancillary data was not rejected: %q", reply)
					}
					table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
					var count int
					if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&count); err != nil || count != 0 {
						t.Fatal("rejected ancillary frame reached the database")
					}
					rtcpExchange(t, path, frame, nil, true)
					deadline := time.Now().Add(2 * time.Second)
					for count == 0 && time.Now().Before(deadline) {
						if err := pool.QueryRow(ctx, "SELECT count(*) FROM "+table).Scan(&count); err != nil {
							t.Fatal(err)
						}
						if count == 0 {
							time.Sleep(10 * time.Millisecond)
						}
					}
					if count != 1 {
						t.Fatal("the first frame was not committed before retransmission")
					}
				}
				if reply := rtcpExchange(t, path, frame, nil, false); reply != rtcpAccepted {
					t.Fatalf("RTCP admission failed: %q", reply)
				}
			} else if err := deliver(ctx, *event, intervals); err != nil {
				t.Fatal(err)
			}
		}
	}
	table := pgx.Identifier{schema, "call_media_rtcp_observation"}.Sanitize()
	var total, senders, receivers, calls int
	var payload []byte
	err = pool.QueryRow(ctx, "SELECT count(*), count(*) FILTER (WHERE packet_type=200),"+
		" count(*) FILTER (WHERE packet_type=201),count(DISTINCT logical_call),jsonb_agg(facts) FROM "+table).
		Scan(&total, &senders, &receivers, &calls, &payload)
	if err != nil || total != 12 || senders != 6 || receivers != 6 || calls != 2 {
		t.Fatalf("unexpected persisted totals: %d %d %d %d, %v", total, senders, receivers, calls, err)
	}
	if bytes.Contains(payload, []byte("192.168.56.")) || bytes.Contains(payload, []byte("call_id")) ||
		bytes.Contains(payload, []byte("sdes")) {
		t.Fatal("stored observation includes input metadata")
	}
}
