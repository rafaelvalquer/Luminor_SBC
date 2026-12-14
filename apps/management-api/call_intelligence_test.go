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
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestCallIntelligenceOverviewUsesObservedSessionFacts(t *testing.T) {
	busy, cancel, answered, bye := int16(486), int16(487), int16(200), int16(481)
	cases := []struct {
		name                   string
		facts                  []callIntelligenceMilestone
		state                  string
		setup, total, billable *int64
	}{
		{"empty", nil, "unknown", nil, nil, nil},
		{"establishing", []callIntelligenceMilestone{{"cdr.started", 10, nil}}, "establishing", nil, nil, nil},
		{"progressing", []callIntelligenceMilestone{{"cdr.progressed", 13, nil}}, "progressing", nil, nil, nil},
		{"answered_only", []callIntelligenceMilestone{{"cdr.answered", 20, &answered}}, "answered", nil, nil, nil},
		{"failed", []callIntelligenceMilestone{{"cdr.started", 10, nil}, {"cdr.ended", 49, &busy}}, "failed", nil, callTestUS(39), nil},
		{"canceled", []callIntelligenceMilestone{{"cdr.ended", 49, &cancel}}, "canceled", nil, nil, nil},
		{"ambiguous_481_without_answer", []callIntelligenceMilestone{{"cdr.started", 10, nil}, {"cdr.ended", 49, &bye}}, "ended", nil, callTestUS(39), nil},
		{"out_of_order_after_answer", []callIntelligenceMilestone{{"cdr.ended", 49, &bye}, {"cdr.started", 10, nil}, {"cdr.answered", 20, &answered}}, "ended", callTestUS(10), callTestUS(39), callTestUS(29)},
		{"observation_lost", []callIntelligenceMilestone{{"cdr.started", 10, nil}, {"cdr.answered", 20, &answered}, {"cdr.observation_lost", 49, nil}}, "unknown", callTestUS(10), nil, nil},
		{"invalid_chronology", []callIntelligenceMilestone{{"cdr.started", 30, nil}, {"cdr.answered", 20, &answered}, {"cdr.ended", 49, &bye}}, "ended", nil, callTestUS(19), nil},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			got := summarizeCallIntelligence(c.facts)
			if got.State != c.state || !sameCallTestUS(got.SetupUS, c.setup) ||
				!sameCallTestUS(got.TotalUS, c.total) || !sameCallTestUS(got.BillableUS, c.billable) || got.PDDUS != nil {
				t.Fatalf("unexpected overview: %+v", got)
			}
		})
	}
}

func callTestUS(value int64) *int64 { return &value }

func sameCallTestUS(first, second *int64) bool {
	return first == nil && second == nil || first != nil && second != nil && *first == *second
}

func TestCallIntelligenceRejectsMalformedIdentityAndCursor(t *testing.T) {
	for _, raw := range []string{
		"", "node=x&boot=y", "node=x&node=z&boot=y&logical_call=q",
		"node=x&boot=y&logical_call=%00", "node=x&boot=y&logical_call=%ff",
		"node=x&boot=y&logical_call=q&unexpected=1", "node=x&boot=y&logical_call=q&after=!",
		"node=x&boot=y&logical_call=" + strings.Repeat("q", 129),
	} {
		if _, _, valid := parseCallIntelligenceQuery(raw); valid {
			t.Fatalf("accepted %q", raw)
		}
	}
	id, cursor, valid := parseCallIntelligenceQuery("node=x&boot=y&logical_call=legacy%2Fpath%2Btest")
	if !valid || id.Call != "legacy/path+test" || cursor != (callIntelligenceCursor{}) {
		t.Fatalf("legacy identity did not round trip: %+v, %+v, %v", id, cursor, valid)
	}
}

func TestCallIntelligencePostgresAuthorizationScopesAndTraceJoin(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_CALL_INTELLIGENCE_DSN")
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
	traceOnly := hex.EncodeToString(entropy[16:]) + hex.EncodeToString(entropy[:16])
	boot, otherBoot := id[:32], id[32:]
	exec(`INSERT INTO luminor.sip_trace (id,node,boot,first_us,last_us,partial) VALUES
		($1,'fixture',$2,1,101,true), ($3,'fixture',$2,1,101,false)`, id, boot, traceOnly)
	defer pool.Exec(ctx, `DELETE FROM luminor.sip_trace WHERE id IN ($1,$2)`, id, traceOnly)
	exec(`INSERT INTO luminor.commercial_session (node,boot,logical_call) VALUES
		('fixture',$1,$3),('fixture',$2,$3),('other',$1,$3)`, boot, otherBoot, id)
	defer pool.Exec(ctx, `DELETE FROM luminor.commercial_session WHERE logical_call=$1`, id)
	exec(`INSERT INTO luminor.cdr_milestone (node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence) VALUES
		('fixture',$1,$3,'',0,'cdr.ended',49,481,3),
		('fixture',$1,$3,'',0,'cdr.started',10,NULL,1),
		('fixture',$1,$3,'',0,'cdr.answered',20,200,2),
		('fixture',$1,$3,'egress',1,'cdr.started',11,NULL,4),
		('fixture',$1,$3,'egress',1,'cdr.ended',15,503,5),
		('fixture',$1,$3,'egress',2,'cdr.started',16,NULL,6),
		('fixture',$1,$3,'egress',2,'cdr.ended',20,200,7),
		('fixture',$1,$3,'ingress',0,'cdr.started',10,NULL,8),
		('fixture',$2,$3,'',0,'cdr.ended',27,486,3)`, boot, otherBoot, id)
	exec(`INSERT INTO luminor.cdr_milestone (node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		SELECT 'fixture',$1,$2,'egress',n,'cdr.started',n,n FROM generate_series(3,66) AS n`, boot, id)
	defer pool.Exec(ctx, `DELETE FROM luminor.cdr_milestone WHERE logical_call=$1`, id)

	makeToken := func(role string) string {
		t.Helper()
		username := "callintel-" + id[:8] + "-" + role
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
	operator, viewer := makeToken("operator"), makeToken("viewer")
	router := chi.NewRouter()
	registerCallIntelligence(router.With(requirePermission(auth.Store{Pool: pool}, "siptrace:read")), pool)
	raw := func(node, boot, key, after string) string {
		return url.Values{"node": {node}, "boot": {boot}, "logical_call": {key}, "after": {after}}.Encode()
	}
	check := func(query, token string, want int) callIntelligenceDetail {
		t.Helper()
		request := httptest.NewRequest(http.MethodGet, "/api/v1/call-intelligence/calls/detail?"+query, nil)
		if token != "" {
			request.Header.Set("Authorization", "Bearer "+token)
		}
		response := httptest.NewRecorder()
		router.ServeHTTP(response, request)
		if response.Code != want {
			t.Fatalf("HTTP %d, want %d: %s", response.Code, want, response.Body.String())
		}
		var detail callIntelligenceDetail
		if want == http.StatusOK {
			if err := json.Unmarshal(response.Body.Bytes(), &detail); err != nil {
				t.Fatal(err)
			}
		}
		return detail
	}
	key := raw("fixture", boot, id, "")
	check(key, "", http.StatusUnauthorized)
	check(key, viewer, http.StatusForbidden)
	check("logical_call="+id, operator, http.StatusBadRequest)
	check(raw("fixture", boot, traceOnly, ""), operator, http.StatusNotFound)

	first := check(key, operator, http.StatusOK)
	if first.SIPTrace == nil || first.SIPTrace.ID != id || !first.SIPTrace.Partial ||
		first.Overview.State != "ended" || first.Overview.FinalSIPCode == nil || *first.Overview.FinalSIPCode != 481 ||
		!sameCallTestUS(first.Overview.SetupUS, callTestUS(10)) || !sameCallTestUS(first.Overview.TotalUS, callTestUS(39)) ||
		!sameCallTestUS(first.Overview.BillableUS, callTestUS(29)) || first.Overview.PDDUS != nil ||
		len(first.Milestones) != 3 || len(first.Attempts) != 64 || len(first.Legs) != 0 || first.Next == "" {
		t.Fatalf("incomplete first page: %+v", first)
	}
	for index, code := range []int16{503, 200} {
		attempt := first.Attempts[index]
		if attempt.Attempt != int64(index+1) || len(attempt.Milestones) != 2 ||
			attempt.Milestones[0].Phase != "cdr.started" || attempt.Milestones[1].Phase != "cdr.ended" ||
			attempt.Milestones[1].SIPResponse == nil || *attempt.Milestones[1].SIPResponse != code {
			t.Fatalf("missing attempt facts: %+v", attempt)
		}
	}
	last := check(raw("fixture", boot, id, first.Next), operator, http.StatusOK)
	if len(last.Attempts) != 2 || last.Attempts[0].Attempt != 65 || last.Attempts[1].Attempt != 66 ||
		len(last.Legs) != 1 || last.Legs[0].Leg != "ingress" || len(last.Milestones) != 3 || last.Next != "" {
		t.Fatalf("incomplete last page: %+v", last)
	}
	inOtherBoot := check(raw("fixture", otherBoot, id, ""), operator, http.StatusOK)
	if inOtherBoot.SIPTrace != nil || inOtherBoot.Overview.State != "failed" || len(inOtherBoot.Attempts) != 0 {
		t.Fatalf("data crossed a generation boundary: %+v", inOtherBoot)
	}
	inOtherNode := check(raw("other", boot, id, ""), operator, http.StatusOK)
	if inOtherNode.SIPTrace != nil || inOtherNode.Overview.State != "unknown" || len(inOtherNode.Milestones) != 0 {
		t.Fatalf("data crossed a node boundary or invented missing facts: %+v", inOtherNode)
	}
}
