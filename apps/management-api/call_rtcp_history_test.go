package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestParseRTCPHistoryQuery(t *testing.T) {
	const identity = "node=n&boot=b&logical_call=legacy%2Fkey"
	for _, raw := range []string{
		identity, identity + "&attempt=0", identity + "&attempt=4294967296",
		identity + "&attempt=2&attempt=3", identity + "&attempt=2&after=", identity + "&attempt=2&after=bad%20value",
		identity + "&attempt=2&extra=1", identity + "&attempt=2&node=other",
	} {
		if _, ok := parseRTCPHistoryQuery(raw); ok {
			t.Fatalf("unexpected valid query %q", raw)
		}
	}
	cursor, ok := parseRTCPHistoryQuery(identity + "&attempt=2")
	if !ok || cursor.Call.Call != "legacy/key" || cursor.Attempt != 2 {
		t.Fatal("valid historical identity was rejected")
	}
	key := rtcpHistoryKey{ObservedUS: 1, Leg: "ingress", CaptureID: 1, PacketType: 201}
	payload, err := json.Marshal(rtcpHistoryPageToken{Scope: cursor.scope(), Last: key})
	if err != nil {
		t.Fatal(err)
	}
	token := base64.RawURLEncoding.EncodeToString(payload)
	if decoded, ok := parseRTCPHistoryQuery(identity + "&attempt=2&after=" + token); !ok || decoded.Last != key {
		t.Fatal("valid cursor rejected")
	}
	for _, wrong := range []string{identity + "&attempt=3", strings.Replace(identity, "boot=b", "boot=c", 1) + "&attempt=2"} {
		if _, ok := parseRTCPHistoryQuery(wrong + "&after=" + token); ok {
			t.Fatal("cursor from a different scope accepted")
		}
	}
}

func TestPostgresRTCPHistory(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_RTCP_HISTORY_DSN")
	if dsn == "" {
		t.Skip("requires the private migrated RTCP proof database")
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
	exec := func(sql string, args ...any) {
		t.Helper()
		if _, err := pool.Exec(ctx, sql, args...); err != nil {
			t.Fatal(err)
		}
	}
	var salt [8]byte
	if _, err := rand.Read(salt[:]); err != nil {
		t.Fatal(err)
	}
	id := callIntelligenceIdentity{Node: "rtcp-" + hex.EncodeToString(salt[:]), Boot: "boot", Call: "call"}
	exec("INSERT INTO luminor.commercial_session (node,boot,logical_call) VALUES ($1,$2,$3),($1,'other',$3)",
		id.Node, id.Boot, id.Call)
	exec("INSERT INTO luminor.call_media_attempt (node,boot,logical_call,attempt,observed_us,facts) VALUES"+
		" ($1,$2,$3,1,1000,'{}'),($1,$2,$3,2,1000,'{}'),($1,'other',$3,1,1000,'{}')", id.Node, id.Boot, id.Call)
	facts := json.RawMessage("{\"reports\":[]}")
	exec("INSERT INTO luminor.call_media_rtcp_observation (node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type,facts)"+
		" SELECT $1,$2,$3,1,'ingress',271,10,n,201,$4 FROM generate_series(0,65) n", id.Node, id.Boot, id.Call, facts)
	exec("INSERT INTO luminor.call_media_rtcp_observation (node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type,facts)"+
		" VALUES ($1,'other',$2,1,'ingress',271,1,900,201,$3)", id.Node, id.Call, facts)

	sender := json.RawMessage("{\"sender\":{\"ntp_seconds\":1,\"ntp_fraction\":0,\"rtp_timestamp\":1,\"packets\":1,\"octets\":1},\"reports\":[]}")
	exec("INSERT INTO luminor.call_media_rtcp_observation (node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type,facts)"+
		" VALUES ($1,$2,$3,1,'ingress',271,10,63,200,$4),($1,$2,$3,1,'ingress',272,10,0,201,$5)",
		id.Node, id.Boot, id.Call, sender, facts)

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
	makeToken := func(role string) string {
		t.Helper()
		var user int64
		if err := pool.QueryRow(ctx, "INSERT INTO luminor.users (username,password_hash,role_name) VALUES ($1,'$argon2id$fixture',$2) RETURNING id",
			id.Node+"-"+role, role).Scan(&user); err != nil {
			t.Fatal(err)
		}
		digest := sha256.Sum256([]byte(id.Node + "-" + role))
		token := base64.RawURLEncoding.EncodeToString(digest[:])
		hash := sha256.Sum256([]byte(token))
		exec("INSERT INTO luminor.sessions (token_hash,user_id,expires_at) VALUES ($1,$2,now() + interval '1 hour')", hash[:], user)
		return token
	}
	operator, viewer := makeToken("operator"), makeToken("viewer")
	router := chi.NewRouter()
	registerCallIntelligence(router.With(requirePermission(auth.Store{Pool: pool}, "siptrace:read")), reader)
	request := func(id callIntelligenceIdentity, attempt uint32, after, token string, status int) rtcpHistoryPage {
		t.Helper()
		params := url.Values{"node": {id.Node}, "boot": {id.Boot}, "logical_call": {id.Call},
			"attempt": {strconv.FormatUint(uint64(attempt), 10)}}
		if after != "" {
			params.Set("after", after)
		}
		req := httptest.NewRequest(http.MethodGet, "/api/v1/call-intelligence/calls/media/rtcp?"+params.Encode(), nil)
		if token != "" {
			req.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		router.ServeHTTP(w, req)
		if w.Code != status {
			t.Fatalf("HTTP %d, want %d: %s", w.Code, status, w.Body.String())
		}
		var page rtcpHistoryPage
		if status == http.StatusOK {
			if w.Header().Get("Cache-Control") != "no-store" || json.Unmarshal(w.Body.Bytes(), &page) != nil {
				t.Fatal("invalid history response")
			}
			if strings.Contains(w.Body.String(), "capture_id") || strings.Contains(w.Body.String(), "sdes") {
				t.Fatal("unexpected source metadata in API response")
			}
		}
		return page
	}
	request(id, 1, "", "", http.StatusUnauthorized)
	request(id, 1, "", viewer, http.StatusForbidden)
	head := request(id, 1, "", operator, http.StatusOK)
	if len(head.Items) != callIntelligencePageSize || head.Items[0].Reporter != 0 ||
		head.Items[callIntelligencePageSize-1].Reporter != uint32(callIntelligencePageSize-1) ||
		head.Items[callIntelligencePageSize-1].PacketType != 200 || head.Next == "" {
		t.Fatal("unexpected first page of timestamp ties")
	}
	tail := request(id, 1, head.Next, operator, http.StatusOK)
	if len(tail.Items) != 4 || tail.Items[0].Reporter != 63 || tail.Items[0].PacketType != 201 ||
		tail.Items[1].Reporter != 64 || tail.Items[2].Reporter != 65 || tail.Items[3].Reporter != 0 || tail.Next != "" {
		t.Fatal("timestamp tie was omitted or duplicated between pages")
	}
	other := id
	other.Boot = "other"
	request(other, 1, head.Next, operator, http.StatusBadRequest)
	isolated := request(other, 1, "", operator, http.StatusOK)
	if len(isolated.Items) != 1 || isolated.Items[0].Reporter != 900 {
		t.Fatal("history from another generation leaked")
	}
	request(id, 2, head.Next, operator, http.StatusBadRequest)
	empty := request(id, 2, "", operator, http.StatusOK)
	if empty.Items == nil || len(empty.Items) != 0 || empty.Next != "" {
		t.Fatal("empty history was not distinguished from a missing attempt")
	}
	request(id, 3, "", operator, http.StatusNotFound)
	for _, bad := range []struct {
		packet int
		facts  string
	}{
		{201, "{\"reports\":[],\"sdes\":\"fixture-private\"}"},
		{201, "{\"reports\":[null]}"},
		{201, "{\"reports\":[{\"source_ssrc\":1,\"fraction_lost\":null}]}"},
		{200, "{\"sender\":{},\"reports\":[]}"},
	} {
		exec("UPDATE luminor.call_media_rtcp_observation SET facts=$4,packet_type=$5 WHERE (node,boot,logical_call)=($1,$2,$3) AND reporter_ssrc=900",
			other.Node, other.Boot, other.Call, json.RawMessage(bad.facts), bad.packet)
		request(other, 1, "", operator, http.StatusServiceUnavailable)
	}
	exec("DELETE FROM luminor.commercial_session WHERE (node,boot,logical_call)=($1,$2,$3)", other.Node, other.Boot, other.Call)
	request(other, 1, "", operator, http.StatusNotFound)
}
