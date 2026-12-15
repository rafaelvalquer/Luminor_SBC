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
	"os"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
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
}
