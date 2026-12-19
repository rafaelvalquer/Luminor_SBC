//go:build linux

package main

import (
	"context"
	"encoding/hex"
	"encoding/json"
	"net/netip"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/cdrspool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

func TestPostgresRTCPHistoryReplay(t *testing.T) {
	dsn, directory := os.Getenv("LUMINOR_LAB_RTCP_HISTORY_DSN"), os.Getenv("LUMINOR_RTCP_HEP_ATTEMPT_DIR")
	if dsn == "" || directory == "" {
		t.Skip("requires private PostgreSQL and the verified SIP/NG capture")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	var cluster string
	if err := pool.QueryRow(ctx, "SHOW cluster_name").Scan(&cluster); err != nil || cluster != "luminor-rtcp-api-proof" {
		t.Fatal("expected the dedicated RTCP API test cluster")
	}
	config := pool.Config()
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		_, err := conn.Exec(ctx, "SET ROLE luminor_alpha_api")
		return err
	}
	reader, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	data, err := os.ReadFile(filepath.Join(directory, "attempts.json"))
	if err != nil {
		t.Fatal(err)
	}
	var paths []struct {
		Node, Generation, Session, Source, Relay, Leg string
		LogicalCall                                   string `json:"logical_call"`
		Attempt                                       uint32
		CaptureID                                     uint32 `json:"capture_id"`
		StartUS                                       int64  `json:"start_us"`
		EndUS                                         int64  `json:"end_us"`
	}
	if err := json.Unmarshal(data, &paths); err != nil || len(paths) != 4 {
		t.Fatal("invalid capture manifest")
	}
	decode := func(dst []byte, digest string) {
		t.Helper()
		if len(digest) != len(dst)*2 {
			t.Fatal("invalid capture digest length")
		}
		if _, err := hex.Decode(dst, []byte(digest)); err != nil {
			t.Fatal("invalid capture digest")
		}
	}
	intervals := make([]mediatrace.RTCPAttemptInterval, 0, len(paths))
	refBySession := make(map[[32]byte]callIntelligenceIdentity)
	for _, path := range paths {
		ref := mediatrace.RTCPAttemptRef{Node: path.Node, Attempt: path.Attempt}
		switch path.Leg {
		case "ingress":
			ref.Leg = mediatrace.RTCPIngress
		case "egress":
			ref.Leg = mediatrace.RTCPEgress
		default:
			t.Fatal("invalid leg")
		}
		var session [32]byte
		decode(session[:], path.Session)
		decode(ref.Boot[:], path.Generation)
		decode(ref.LogicalCall[:], path.LogicalCall)
		interval, err := mediatrace.NewRTCPAttemptInterval(ref, path.CaptureID, session, netip.MustParseAddrPort(path.Source),
			netip.MustParseAddrPort(path.Relay), path.StartUS, path.EndUS)
		if err != nil {
			t.Fatal(err)
		}
		intervals = append(intervals, interval)
		refBySession[session] = callIntelligenceIdentity{path.Node, path.Generation, path.LogicalCall}
		if _, err := pool.Exec(ctx, "INSERT INTO luminor.commercial_session (node,boot,logical_call) VALUES ($1,$2,$3) ON CONFLICT DO NOTHING",
			path.Node, path.Generation, path.LogicalCall); err != nil {
			t.Fatal(err)
		}
		if _, err := pool.Exec(ctx, "INSERT INTO luminor.call_media_attempt (node,boot,logical_call,attempt,observed_us,facts)"+
			" VALUES ($1,$2,$3,$4,$5,jsonb_build_object('ng_session_sha256',$6::text)) ON CONFLICT DO NOTHING",
			path.Node, path.Generation, path.LogicalCall, int64(path.Attempt), path.EndUS, path.Session); err != nil {
			t.Fatal(err)
		}
	}
	encoded, err := os.ReadFile(filepath.Join(directory, "switch.hex"))
	if err != nil {
		t.Fatal(err)
	}
	deliver := cdrspool.RTCPObservationSink(pool, "luminor")
	counts := make(map[callIntelligenceIdentity]int)
	for _, raw := range strings.Fields(string(encoded)) {
		packet, err := hex.DecodeString(raw)
		if err != nil {
			t.Fatal(err)
		}
		event, err := mediatrace.DecodeRTCPHEP(packet, 271)
		if err != nil || event == nil {
			t.Fatalf("invalid capture datagram: %v", err)
		}
		if err := deliver(ctx, *event, intervals); err != nil {
			t.Fatal(err)
		}
		counts[refBySession[event.SessionKey]] += len(event.Reports)
	}
	if len(counts) != 2 {
		t.Fatal("expected two calls from capture")
	}
	for ref, count := range counts {
		page, err := loadCallRTCPHistory(ctx, reader, rtcpHistoryCursor{Call: ref, Attempt: 2})
		if err != nil {
			t.Fatal(err)
		}
		reports, senders := 0, 0
		for _, item := range page.Items {
			reports += len(item.Reports)
			if item.Sender != nil {
				senders++
			}
		}
		if len(page.Items) != 2*count || reports != count || senders != count || page.Next != "" {
			t.Fatal("persisted failover capture does not match the API")
		}
	}
}
