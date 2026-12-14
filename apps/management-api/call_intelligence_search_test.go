package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
)

func TestCallSearchValidatesIntervalAndCursorScope(t *testing.T) {
	from, to := "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"
	valid := url.Values{"from": {from}, "to": {to}, "node": {"lab"}, "final_sip_code": {"200"}}
	scope, position, ok := parseCallSearchQuery(valid.Encode())
	if !ok || position != nil || scope.ToUS-scope.FromUS != int64(24*time.Hour/time.Microsecond) {
		t.Fatalf("rejected valid interval: %+v, %+v", scope, position)
	}
	raw, err := json.Marshal(callSearchCursor{Scope: scope, Position: callSearchPosition{scope.FromUS, callIntelligenceIdentity{"lab", "boot", "call"}}})
	if err != nil {
		t.Fatal(err)
	}
	valid.Set("after", base64.RawURLEncoding.EncodeToString(raw))
	if _, position, ok := parseCallSearchQuery(valid.Encode()); !ok || position == nil || position.Identity.Call != "call" {
		t.Fatalf("rejected valid cursor: %+v", position)
	}
	valid.Set("final_sip_code", "503")
	interval := "from=" + from + "&to=" + to
	for _, raw := range []string{
		"", "from=" + from, "from=" + to + "&to=" + from, "from=" + from + "&to=" + from,
		"from=" + from + "&to=2027-01-02T00:00:00Z",
		"from=2026-12-01T00:00:00.0000001Z&to=" + to,
		interval + "&node=", interval + "&node=lab&node=other", interval + "&unexpected=1",
		interval + "&final_sip_code=199", interval + "&final_sip_code=700", interval + "&after=!",
		interval + "&node=" + strings.Repeat("q", 129), valid.Encode(),
	} {
		if _, _, ok := parseCallSearchQuery(raw); ok {
			t.Fatalf("accepted invalid query: %q", raw)
		}
	}
}

func TestCallSearchPostgresPagesObservedStartsAndEnforcesAuthorization(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_CALL_INTELLIGENCE_DSN")
	if dsn == "" {
		t.Skip("provide a private PostgreSQL database migrated through call_intelligence_search")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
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
	var entropy [8]byte
	if _, err := rand.Read(entropy[:]); err != nil {
		t.Fatal(err)
	}
	base := "search-" + hex.EncodeToString(entropy[:])
	nodeA, nodeB := base+"a", base+"b"
	defer pool.Exec(ctx, "DELETE FROM luminor.commercial_session WHERE node IN ($1,$2)", nodeA, nodeB)
	defer pool.Exec(ctx, "DELETE FROM luminor.cdr_milestone WHERE node IN ($1,$2)", nodeA, nodeB)
	from := time.Date(2050, time.December, 1, 0, 0, 0, 0, time.UTC)
	to := from.Add(time.Second)
	start := from.UnixMicro() + 1
	exec(`INSERT INTO luminor.commercial_session(node,boot,logical_call)
		SELECT $1, 'boot-a', 'call-' || lpad(n::text,3,'0') FROM generate_series(1,66) n
		UNION ALL SELECT $1,'boot-b','call-001'
		UNION ALL SELECT $2,'boot-a','call-001'
		UNION ALL SELECT $1,'boot-a','before'
		UNION ALL SELECT $1,'boot-a','at-end'
		UNION ALL SELECT $1,'boot-a','no-start'`, nodeA, nodeB)
	exec(`INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		SELECT node,boot,logical_call,'',0,'cdr.started', CASE logical_call WHEN 'before' THEN $3::bigint-2
		    WHEN 'at-end' THEN $4::bigint ELSE $3::bigint END,1
		FROM luminor.commercial_session WHERE node IN ($1,$2) AND logical_call <> 'no-start'`, nodeA, nodeB, start, to.UnixMicro())
	exec(`INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence) VALUES
		($1,'boot-b','call-001','',0,'cdr.ended',$2::bigint+1000,200,3),
		($1,'boot-b','call-001','',0,'cdr.answered',$2::bigint+100,200,2),
		($1,'boot-b','call-001','egress',1,'cdr.ended',$2::bigint+40,503,2),
		($1,'boot-a','call-066','egress',1,'cdr.ended',$2::bigint+45,200,2),
		($1,'boot-a','no-start','',0,'cdr.ended',$2::bigint+150,200,2)`, nodeA, start)

	makeToken := func(role string) string {
		t.Helper()
		username := base + "-" + role
		var user int64
		if err := pool.QueryRow(ctx, `INSERT INTO luminor.users (username,password_hash,role_name)
			VALUES ($1,'$argon2id$fixture',$2) RETURNING id`, username, role).Scan(&user); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _, _ = pool.Exec(context.Background(), "DELETE FROM luminor.users WHERE id=$1", user) })
		secret := sha256.Sum256([]byte(username))
		token := base64.RawURLEncoding.EncodeToString(secret[:])
		digest := sha256.Sum256([]byte(token))
		exec("INSERT INTO luminor.sessions (token_hash,user_id,expires_at) VALUES ($1,$2,now() + interval '1 hour')", digest[:], user)
		return token
	}

	operator, viewer := makeToken("operator"), makeToken("viewer")
	router := chi.NewRouter()
	registerCallIntelligence(router.With(requirePermission(auth.Store{Pool: pool}, "siptrace:read")), pool)
	params := url.Values{"from": {from.Format(time.RFC3339Nano)}, "to": {to.Format(time.RFC3339Nano)}}
	check := func(token string, status int) callSearchPage {
		t.Helper()
		request := httptest.NewRequest(http.MethodGet, "/api/v1/call-intelligence/calls?"+params.Encode(), nil)
		if token != "" {
			request.Header.Set("Authorization", "Bearer "+token)
		}
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, request)
		if rec.Code != status {
			t.Fatalf("HTTP %d, want %d: %s", rec.Code, status, rec.Body.String())
		}
		var page callSearchPage
		if status == http.StatusOK {
			if err := json.Unmarshal(rec.Body.Bytes(), &page); err != nil {
				t.Fatal(err)
			}
			if rec.Header().Get("Cache-Control") != "no-store" || page.Calls == nil {
				t.Fatal("unexpected cache or missing result array")
			}
		}
		return page
	}
	check("", http.StatusUnauthorized)
	check(viewer, http.StatusForbidden)

	var expected = []callIntelligenceIdentity{{nodeB, "boot-a", "call-001"}, {nodeA, "boot-b", "call-001"}}
	for i := 66; i >= 1; i-- {
		expected = append(expected, callIntelligenceIdentity{nodeA, "boot-a", fmt.Sprintf("call-%03d", i)})
	}
	first := check(operator, http.StatusOK)
	if len(first.Calls) != callIntelligencePageSize || first.Next == "" {
		t.Fatalf("missing first page: %d calls, next=%q", len(first.Calls), first.Next)
	}
	// A corrected start on an already returned call would sort after this
	// cursor if searching still used the mutable milestone timestamp.
	exec(`UPDATE luminor.cdr_milestone SET observed_us=$1 WHERE node=$2 AND boot='boot-a'
		AND logical_call='call-001' AND leg='' AND attempt=0 AND phase='cdr.started'`, from.UnixMicro(), nodeB)
	params.Set("after", first.Next)
	last := check(operator, http.StatusOK)
	got := make([]callIntelligenceIdentity, 0, len(expected))
	for _, row := range append(first.Calls, last.Calls...) {
		got = append(got, row.Identity)
		if row.SearchStartedUS != start || row.Overview.StartedUS == nil || *row.Overview.StartedUS != start || row.Overview.PDDUS != nil {
			t.Fatalf("unexpected start time or invented PDD: %+v", row.Overview)
		}
	}
	if !slices.Equal(got, expected) || last.Next != "" {
		t.Fatalf("invalid pagination across node and boot with equal timestamps: got %v, want %v", got, expected)
	}

	params.Set("node", nodeA)
	check(operator, http.StatusBadRequest)
	params.Del("after")
	params.Set("node", nodeB)
	corrected := check(operator, http.StatusOK)
	if len(corrected.Calls) != 1 || corrected.Calls[0].SearchStartedUS != start ||
		!sameCallTestUS(corrected.Calls[0].Overview.StartedUS, callTestUS(from.UnixMicro())) {
		t.Fatalf("missing first-search anchor or corrected observed start: %+v", corrected)
	}
	params.Set("node", nodeA)
	filtered := check(operator, http.StatusOK)
	if len(filtered.Calls) != callIntelligencePageSize || filtered.Next == "" {
		t.Fatalf("missing node-filtered first page: %d calls, next=%q", len(filtered.Calls), filtered.Next)
	}
	params.Set("after", filtered.Next)
	tail := check(operator, http.StatusOK)
	if len(tail.Calls) != 3 || tail.Calls[2].Identity.Call != "call-001" || tail.Next != "" {
		t.Fatalf("incorrect node-filtered last page: %+v", tail)
	}
	params.Del("after")
	params.Set("final_sip_code", "503")
	if page := check(operator, http.StatusOK); len(page.Calls) != 0 {
		t.Fatal("attempt code used as the final session code")
	}
	params.Set("final_sip_code", "200")
	page := check(operator, http.StatusOK)
	if len(page.Calls) != 1 || page.Calls[0].Identity != expected[1] || page.Calls[0].Overview.State != "ended" ||
		page.Calls[0].Overview.FinalSIPCode == nil || *page.Calls[0].Overview.FinalSIPCode != 200 ||
		!sameCallTestUS(page.Calls[0].Overview.SetupUS, callTestUS(100)) || page.Next != "" {
		t.Fatalf("invalid final-code filter or fabricated milestones: %+v", page)
	}
}
