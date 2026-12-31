package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/sipsessions"
)

func TestTraceCursor(t *testing.T) {
	for _, value := range []string{"1", "0:key", "1:", "-1:key", "x:key"} {
		if _, _, valid := traceCursor(value); valid {
			t.Fatalf("accepted %q", value)
		}
	}
	if stamp, key, valid := traceCursor("42:71"); !valid || stamp != 42 || key != "71" {
		t.Fatal("valid cursor did not round trip")
	}
}

func TestSIPTraceExportUnavailable(t *testing.T) {
	router := chi.NewRouter()
	registerSIPTraces(router, nil)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/api/v1/sip-traces/"+strings.Repeat("a", 64)+"/export", nil))
	if response.Code != http.StatusServiceUnavailable || response.Header().Get("Content-Disposition") != "" || response.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("unexpected unavailable response: %d %v", response.Code, response.Header())
	}
}

func TestSIPTraceExportConsistentSnapshot(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_SIP_TRACE_DSN")
	if dsn == "" {
		t.Skip("provide a private PostgreSQL database migrated through sip_trace")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		t.Fatal(err)
	}
	// The writer, blocked reader and observer need separate connections.
	config.MaxConns = 4
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	var entropy [32]byte
	if _, err := rand.Read(entropy[:]); err != nil {
		t.Fatal(err)
	}
	id := hex.EncodeToString(entropy[:])
	if _, err := pool.Exec(ctx, `INSERT INTO luminor.sip_trace (id,node,boot,first_us,last_us,partial)
		VALUES ($1,'snapshot-fixture',$2,1,1,false)`, id, id[:32]); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		cleanup, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		if _, err := pool.Exec(cleanup, `DELETE FROM luminor.sip_trace WHERE id=$1`, id); err != nil {
			t.Errorf("remove trace fixture: %v", err)
		}
	})
	const addMessage = `INSERT INTO luminor.sip_trace_message (trace_id,observed_us,leg,direction,method,cseq,transaction_key)
		VALUES ($1,$2,'ingress','in','INVITE',$2,decode(repeat('00',32),'hex'))`
	if _, err := pool.Exec(ctx, addMessage, id, 1); err != nil {
		t.Fatal(err)
	}

	writer, err := pool.BeginTx(ctx, pgx.TxOptions{})
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		_ = writer.Rollback(cleanup)
	}()
	var writerPID int32
	if err := writer.QueryRow(ctx, `SELECT pg_backend_pid()`).Scan(&writerPID); err != nil {
		t.Fatal(err)
	}
	if _, err := writer.Exec(ctx, `LOCK TABLE luminor.sip_trace_message IN ACCESS EXCLUSIVE MODE`); err != nil {
		t.Fatal(err)
	}

	type exportResult struct {
		detail sipTraceDetail
		err    error
	}
	readerCtx, stopReader := context.WithCancel(ctx)
	defer stopReader()
	result := make(chan exportResult, 1)
	go func() {
		detail, err := exportSIPTrace(readerCtx, pool, id)
		result <- exportResult{detail, err}
	}()

	// The message query starts only after the reader has fetched the trace,
	// so this observed lock proves its snapshot predates the next commit.
	waitCtx, stopWait := context.WithTimeout(ctx, 2*time.Second)
	defer stopWait()
	ticker := time.NewTicker(10 * time.Millisecond)
	defer ticker.Stop()
	for {
		var blocked bool
		err := pool.QueryRow(waitCtx, `SELECT EXISTS (
			SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'
			AND $1=ANY(pg_blocking_pids(pid)) AND query LIKE 'SELECT id,observed_us,leg,direction,attempt,method,cseq,status,%'
		)`, writerPID).Scan(&blocked)
		if err != nil {
			t.Fatalf("observe export waiting for writer: %v", err)
		}
		if blocked {
			break
		}
		select {
		case early := <-result:
			t.Fatalf("export completed before writer released the message table: %v", early.err)
		case <-waitCtx.Done():
			t.Fatal("export did not wait on message table")
		case <-ticker.C:
		}
	}
	if _, err := writer.Exec(ctx, addMessage, id, 2); err != nil {
		t.Fatal(err)
	}
	if _, err := writer.Exec(ctx, `UPDATE luminor.sip_trace SET last_us=2 WHERE id=$1`, id); err != nil {
		t.Fatal(err)
	}
	if err := writer.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	select {
	case old := <-result:
		if old.err != nil || old.detail.Trace.LastUS != 1 || len(old.detail.Messages) != 1 || old.detail.Messages[0].CSeq != 1 {
			t.Fatalf("export mixed snapshots (%v), last=%d messages=%d", old.err, old.detail.Trace.LastUS, len(old.detail.Messages))
		}
	case <-ctx.Done():
		t.Fatal("export did not finish after writer commit")
	}
	newDetail, err := exportSIPTrace(ctx, pool, id)
	if err != nil || newDetail.Trace.LastUS != 2 || len(newDetail.Messages) != 2 || newDetail.Messages[0].CSeq != 1 || newDetail.Messages[1].CSeq != 2 {
		t.Fatalf("new export missed committed change (%v), last=%d messages=%d", err, newDetail.Trace.LastUS, len(newDetail.Messages))
	}
}

func TestSIPTracePostgresAuthorizationAndPagination(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_SIP_TRACE_DSN")
	if dsn == "" {
		t.Skip("provide a private PostgreSQL database migrated through sip_trace")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	exec := func(query string, args ...any) {
		t.Helper()
		if _, err := pool.Exec(ctx, query, args...); err != nil {
			t.Fatal(err)
		}
	}
	var entropy [32]byte
	if _, err := rand.Read(entropy[:]); err != nil {
		t.Fatal(err)
	}
	id := hex.EncodeToString(entropy[:])
	dead := hex.EncodeToString(entropy[16:]) + hex.EncodeToString(entropy[:16])
	boot := id[:32]
	exec(`INSERT INTO luminor.sip_trace (id,node,boot,first_us,last_us,partial) VALUES ($1,'fixture',$2,1,101,true)`, id, boot)
	defer pool.Exec(ctx, `DELETE FROM luminor.sip_trace WHERE id=$1`, id)
	exec(`INSERT INTO luminor.sip_trace_expired (id,expired_us) VALUES ($1,99)`, dead)
	defer pool.Exec(ctx, `DELETE FROM luminor.sip_trace_expired WHERE id=$1`, dead)
	exec(`INSERT INTO luminor.sip_trace_message (trace_id,observed_us,leg,direction,method,cseq,transaction_key)
		SELECT $1, n, 'ingress', 'in', 'INVITE', n, decode(repeat('00',32),'hex') FROM generate_series(1,101) AS n`, id)
	exec(`UPDATE luminor.sip_trace_message SET diagnostic_transport='udp', diagnostic_sip_bytes=432
		WHERE trace_id=$1 AND cseq=101`, id)
	exec(`INSERT INTO luminor.commercial_session (node,boot,logical_call) VALUES ('fixture',$1,$2)`, boot, id)
	defer pool.Exec(ctx, `DELETE FROM luminor.commercial_session WHERE node='fixture' AND boot=$1 AND logical_call=$2`, boot, id)
	exec(`INSERT INTO luminor.cdr_milestone (node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence)
		VALUES ('fixture',$1,$2,'egress',1,'cdr.ended',9,503,5)`, boot, id)
	defer pool.Exec(ctx, `DELETE FROM luminor.cdr_milestone WHERE node='fixture' AND boot=$1 AND logical_call=$2`, boot, id)
	makeToken := func(role string) string {
		t.Helper()
		username := "ladder-" + id[:8] + "-" + role
		var user int64
		if err := pool.QueryRow(ctx, `INSERT INTO luminor.users (username,password_hash,role_name)
			VALUES ($1,'$argon2id$fixture',$2) RETURNING id`, username, role).Scan(&user); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() {
			_, _ = pool.Exec(context.Background(), `DELETE FROM luminor.sessions WHERE user_id=$1`, user)
			_, _ = pool.Exec(context.Background(), `DELETE FROM luminor.users WHERE id=$1`, user)
		})
		secret := sha256.Sum256([]byte(username))
		token := base64.RawURLEncoding.EncodeToString(secret[:])
		digest := sha256.Sum256([]byte(token))
		exec(`INSERT INTO luminor.sessions (token_hash,user_id,expires_at) VALUES ($1,$2,now() + interval '1 hour')`, digest[:], user)
		return token
	}
	viewer, operator := makeToken("viewer"), makeToken("operator")
	t.Run("live inventory permission", func(t *testing.T) {
		requests := 0
		client := &http.Client{Transport: compilerTestTransport(func(r *http.Request) (*http.Response, error) {
			requests++
			if r.URL.Path != sipsessions.AgentPath || r.Header.Get("Authorization") != "" {
				t.Fatal("unexpected request or credential forwarded to agent")
			}
			return &http.Response{StatusCode: http.StatusOK,
				Body: io.NopCloser(strings.NewReader(`{"version":1,"legs":[],"next_cursor":""}`))}, nil
		})}
		handler := routes(client, auth.Store{Pool: pool}, t.Context(), scrapeCredentials{})
		for _, tc := range []struct {
			token string
			want  int
		}{{"", http.StatusUnauthorized}, {viewer, http.StatusForbidden}, {operator, http.StatusOK}} {
			request := httptest.NewRequest(http.MethodGet, sipsessions.APIPath, nil)
			request.Header.Set("Authorization", "Bearer "+tc.token)
			response := httptest.NewRecorder()
			handler.ServeHTTP(response, request)
			if response.Code != tc.want {
				t.Fatalf("HTTP %d, want %d", response.Code, tc.want)
			}
		}
		if requests != 1 {
			t.Fatalf("expected only the authorized agent query, got %d", requests)
		}
	})
	router := chi.NewRouter()
	registerSIPTraces(router.With(requirePermission(auth.Store{Pool: pool}, "siptrace:read")), pool)
	check := func(path, token string, want int) *httptest.ResponseRecorder {
		t.Helper()
		request := httptest.NewRequest(http.MethodGet, "/api/v1/sip-traces"+path, nil)
		if token != "" {
			request.Header.Set("Authorization", "Bearer "+token)
		}
		response := httptest.NewRecorder()
		router.ServeHTTP(response, request)
		if response.Code != want {
			t.Fatalf("HTTP %d, want %d: %s", response.Code, want, response.Body.String())
		}
		return response
	}
	check("/"+id, "", http.StatusUnauthorized)
	check("/"+id, viewer, http.StatusForbidden)
	check("/"+dead, operator, http.StatusGone)
	check("?before=garbage", operator, http.StatusBadRequest)
	if list := check("", operator, http.StatusOK); !strings.Contains(list.Body.String(), id) {
		t.Fatal("trace missing from list")
	}
	result := check("/"+id, operator, http.StatusOK)
	var first sipTraceDetail
	if err := json.Unmarshal(result.Body.Bytes(), &first); err != nil || !first.Trace.Partial || len(first.Messages) != 100 || first.Next == "" ||
		len(first.Milestones) != 1 || first.Milestones[0].Status == nil || *first.Milestones[0].Status != 503 {
		t.Fatalf("unexpected first page (%v): %+v", err, first)
	}
	if strings.Contains(result.Body.String(), "\"diagnostic\"") {
		t.Fatal("historical messages must omit diagnostic metadata")
	}
	result = check("/"+id+"?after="+first.Next, operator, http.StatusOK)
	var last sipTraceDetail
	if err := json.Unmarshal(result.Body.Bytes(), &last); err != nil || len(last.Messages) != 1 || last.Messages[0].CSeq != 101 || last.Next != "" {
		t.Fatalf("unexpected second page (%v): %+v", err, last)
	}
	if got := last.Messages[0].Diagnostic; got == nil || *got != (sipTraceDiagnostic{Transport: "udp", SIPBytes: 432}) {
		t.Fatalf("unexpected diagnostic metadata: %+v", got)
	}

	exportPath := "/" + id + "/export"
	checkExportError := func(path, token string, status int) {
		t.Helper()
		response := check(path, token, status)
		if response.Header().Get("Content-Disposition") != "" || response.Header().Get("Cache-Control") != "no-store" {
			t.Fatalf("unexpected error headers: %v", response.Header())
		}
	}
	checkExportError(exportPath, "", http.StatusUnauthorized)
	checkExportError(exportPath, viewer, http.StatusForbidden)
	checkExportError("/"+dead+"/export", operator, http.StatusGone)
	checkExportError("/invalid/export", operator, http.StatusNotFound)
	missing := sha256.Sum256([]byte("missing-" + id))
	checkExportError("/"+hex.EncodeToString(missing[:])+"/export", operator, http.StatusNotFound)
	checkExportError(exportPath+"?after=1:1", operator, http.StatusBadRequest)
	checkExportError(exportPath+"?unknown=", operator, http.StatusBadRequest)

	checkExport := func() sipTraceDetail {
		t.Helper()
		response := check(exportPath, operator, http.StatusOK)
		if response.Header().Get("Content-Disposition") != `attachment; filename="luminor-sip-trace.json"` ||
			response.Header().Get("Content-Type") != "application/json" || response.Header().Get("Cache-Control") != "no-store" {
			t.Fatalf("unexpected export headers: %v", response.Header())
		}
		objectFields := func(raw []byte, fields ...string) map[string]json.RawMessage {
			t.Helper()
			var object map[string]json.RawMessage
			if err := json.Unmarshal(raw, &object); err != nil || len(object) != len(fields) {
				t.Fatalf("unexpected export object (%v), fields=%d; want %d", err, len(object), len(fields))
			}
			for _, field := range fields {
				if _, ok := object[field]; !ok {
					t.Fatalf("export object missing %q", field)
				}
			}
			return object
		}
		object := objectFields(response.Body.Bytes(), "trace", "messages", "milestones", "next")
		objectFields(object["trace"], "id", "node", "first_us", "last_us", "partial")
		var messages, milestones []json.RawMessage
		if err := json.Unmarshal(object["messages"], &messages); err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(object["milestones"], &milestones); err != nil {
			t.Fatal(err)
		}
		for _, raw := range messages {
			var message sipTraceMessage
			if err := json.Unmarshal(raw, &message); err != nil {
				t.Fatal(err)
			}
			fields := []string{"id", "observed_us", "leg", "direction", "attempt", "method", "cseq", "status"}
			if message.Diagnostic != nil {
				fields = append(fields, "diagnostic")
				metadata := objectFields(raw, fields...)
				objectFields(metadata["diagnostic"], "transport", "sip_bytes")
			} else {
				objectFields(raw, fields...)
			}
		}
		for _, raw := range milestones {
			objectFields(raw, "attempt", "phase", "observed_us", "status")
		}
		var detail sipTraceDetail
		if err := json.Unmarshal(response.Body.Bytes(), &detail); err != nil || detail.Next != "" {
			t.Fatalf("unexpected export (%v), next=%q", err, detail.Next)
		}
		return detail
	}
	export := checkExport()
	if !reflect.DeepEqual(export.Trace, first.Trace) || !reflect.DeepEqual(export.Messages, append(first.Messages, last.Messages...)) ||
		!reflect.DeepEqual(export.Milestones, first.Milestones) {
		t.Fatal("export did not match both pages and their milestones")
	}
	// Exercise the exact limits, including equal message timestamps ordered by ID.
	exec(`INSERT INTO luminor.sip_trace_message (trace_id,observed_us,leg,direction,method,cseq,transaction_key)
		SELECT $1, CASE WHEN n=102 THEN 101 ELSE n END, 'ingress','in','INVITE',n,decode(repeat('00',32),'hex')
		FROM generate_series(102,1000) AS n`, id)
	exec(`UPDATE luminor.sip_trace SET last_us=1000 WHERE id=$1`, id)
	exec(`INSERT INTO luminor.cdr_milestone (node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		SELECT 'fixture',$1,$2,'egress',n,'cdr.ended',n,n FROM generate_series(2,256) AS n`, boot, id)
	export = checkExport()
	if len(export.Messages) != sipTraceExportMessageLimit || len(export.Milestones) != sipTraceExportMilestoneLimit || !export.Trace.Partial {
		t.Fatalf("unexpected exact-limit counts: messages=%d milestones=%d", len(export.Messages), len(export.Milestones))
	}
	for i, message := range export.Messages {
		if message.CSeq != int64(i+1) || message.Attempt != nil || message.Status != nil {
			t.Fatalf("unexpected message %d: %+v", i, message)
		}
	}
	for i, milestone := range export.Milestones {
		if i > 0 && export.Milestones[i-1].ObservedUS > milestone.ObservedUS {
			t.Fatalf("milestone out of order at %d", i)
		}
		if milestone.Attempt != 1 && milestone.Status != nil {
			t.Fatalf("unexpected milestone status: %+v", milestone)
		}
	}
	// Existing pagination still exposes its original limits, even for a large trace.
	var page sipTraceDetail
	if err := json.Unmarshal(check("/"+id, operator, http.StatusOK).Body.Bytes(), &page); err != nil ||
		len(page.Messages) != sipTracePageSize || len(page.Milestones) != sipTraceMilestoneLimit || page.Next == "" {
		t.Fatalf("detail pagination changed (%v), messages=%d milestones=%d", err, len(page.Messages), len(page.Milestones))
	}
	exec(`INSERT INTO luminor.sip_trace_message (trace_id,observed_us,leg,direction,method,cseq,transaction_key)
		VALUES ($1,1001,'ingress','in','INVITE',1001,decode(repeat('00',32),'hex'))`, id)
	checkExportError(exportPath, operator, http.StatusRequestEntityTooLarge)
	exec(`DELETE FROM luminor.sip_trace_message WHERE trace_id=$1 AND cseq=1001`, id)
	exec(`INSERT INTO luminor.cdr_milestone (node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		VALUES ('fixture',$1,$2,'egress',257,'cdr.ended',257,257)`, boot, id)
	checkExportError(exportPath, operator, http.StatusRequestEntityTooLarge)
}
