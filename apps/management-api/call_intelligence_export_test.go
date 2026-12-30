package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/csv"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/auth"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

func TestCallExportQueryAndText(t *testing.T) {
	interval := "from=2050-12-01T00:00:00Z&to=2050-12-02T00:00:00Z"
	if _, _, valid := parseCallSearchQueryWithCursor(interval+"&node=fixture&final_sip_code=200", false); !valid {
		t.Fatal("valid export query rejected")
	}
	for _, raw := range []string{interval + "&after=", interval + "&after=x", interval + "&node=x&node=y", interval + "&unexpected=1",
		interval + "&node=", "from=2050-12-01T00:00:00Z&to=2051-01-02T00:00:00Z"} {
		if _, _, valid := parseCallSearchQueryWithCursor(raw, false); valid {
			t.Fatalf("accepted invalid export query %q", raw)
		}
	}
	for _, value := range []string{"=formula", "  +12", "-42", "@a", "\ttext", "\rtext", "\ntext", " \uFEFF＝a", "＋a", "－a", "＠a"} {
		if got := callExportText(value); got != "'"+value {
			t.Fatalf("formula defense failed for %q", value)
		}
	}
	for _, value := range []string{"normal", "", "text\r\nwith\"quote\""} {
		if got := callExportText(value); got != value {
			t.Fatalf("text unexpectedly modified: %q", value)
		}
	}
	router := chi.NewRouter()
	registerCallIntelligenceSearch(router, nil)
	response := httptest.NewRecorder()
	router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/api/v1/call-intelligence/calls/export?"+interval, nil))
	if response.Code != 503 || response.Header().Get("Content-Disposition") != "" || response.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("unexpected unavailable response: %d %v", response.Code, response.Header())
	}
}

func TestCallExportPostgres(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_CALL_INTELLIGENCE_DSN")
	if dsn == "" {
		t.Skip("provide a private PostgreSQL database migrated through Call Intelligence")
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
	node := "export-" + hex.EncodeToString(entropy[:])
	other := node + "-other"
	for _, table := range []string{"commercial_session", "cdr_milestone", "call_routing_attempt", "call_media_attempt"} {
		table := table
		t.Cleanup(func() {
			if _, err := pool.Exec(context.Background(), "DELETE FROM luminor."+table+" WHERE node IN ($1,$2)", node, other); err != nil {
				t.Errorf("remove fixture from %s: %v", table, err)
			}
		})
	}
	from := time.Date(2050, time.December, 1, 0, 0, 0, 0, time.UTC)
	start := from.UnixMicro() + 123456
	to := from.Add(time.Second)
	const formulaID = "=literal\r\ncomma,quote\""
	exec(`INSERT INTO luminor.commercial_session(node,boot,logical_call)
		SELECT $1,'boot-a','call-' || lpad(n::text,3,'0') FROM generate_series(1,99) n
		UNION ALL SELECT $1,'boot-b','call-001' UNION ALL SELECT $1,'boot-a',$3 UNION ALL SELECT $2,'boot-a','call-001'
		UNION ALL SELECT $1,'boot-a','at-end' UNION ALL SELECT $1,'boot-a','no-start'`, node, other, formulaID)
	exec(`INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		SELECT node,boot,logical_call,'',0,'cdr.started',CASE logical_call WHEN 'at-end' THEN $4::bigint ELSE $3::bigint END,1
		FROM luminor.commercial_session WHERE node IN ($1,$2) AND logical_call <> 'no-start'`, node, other, start, to.UnixMicro())
	exec(`INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence) VALUES
		($1,'boot-a','call-001','',0,'cdr.answered',$3,200,2),
		($1,'boot-a','call-001','',0,'cdr.ended',$3,200,3),
		($1,'boot-a','call-001','egress',1,'cdr.started',$3,NULL,1),
		($1,'boot-a','call-001','egress',1,'cdr.ended',$3,503,2),
		($1,'boot-a','call-001','egress',2,'cdr.started',$3,NULL,3),
		($1,'boot-a','call-001','egress',2,'cdr.ended',$3,200,4),
		($1,'boot-a','call-001','ingress',3,'cdr.ended',$3,200,5),
		($1,'boot-a','call-002','egress',1,'cdr.ended',$3,200,2),
		($1,'boot-a','call-002','egress',2,'cdr.ended',$3,202,3),
		($1,'boot-a','call-003','egress',2,'cdr.ended',$3,503,2),
		($1,'boot-b','call-001','egress',1,'cdr.ended',$3,200,2),
		($2,'boot-a','call-001','egress',4,'cdr.ended',$3,200,2),
		($1,'boot-a',$4,'',0,'cdr.observation_lost',$3,NULL,2)`, node, other, start, formulaID)

	route := func(n uint32, observed int64, host string) routingtrace.Attempt {
		return routingtrace.Attempt{Number: n, ObservedUS: observed, Ingress: "entry", Route: "rule", Group: "group", Strategy: "priority", Host: host, Port: 5060, Profile: "default", MediaEngine: "standard"}
	}
	addRoute := func(n, boot, call string, fact routingtrace.Attempt) {
		t.Helper()
		data, err := json.Marshal(fact)
		if err != nil {
			t.Fatal(err)
		}
		exec(`INSERT INTO luminor.call_routing_attempt(node,boot,logical_call,attempt,observed_us,facts) VALUES($1,$2,$3,$4,$5,$6)`, n, boot, call, fact.Number, fact.ObservedUS, data)
	}
	first := route(1, start, "failed-host")
	first.EgressTrunk = "primary-operator"
	first.ProfileSHA256 = strings.Repeat("ab", 32)
	first.Evaluation = &routingtrace.Evaluation{
		Excluded: []routingtrace.CandidateExclusion{{Trunk: "unhealthy-operator", Reason: "probe_ineligible"}},
		Passed:   []routingtrace.AdmissionCheck{{Policy: "rate", Scope: "trunk"}},
	}
	addRoute(node, "boot-a", "call-001", first)
	success := route(2, start+1, "successful-host")
	success.RetryCode = 503
	success.EgressTrunk = "selected-operator"
	success.MediaRelayMode = "w2"
	success.ProfileSHA256 = strings.Repeat("ab", 32)
	addRoute(node, "boot-a", "call-001", success)
	later := route(3, start+2, "later-host")
	later.EgressTrunk = "not-selected"
	later.ProfileSHA256 = strings.Repeat("cd", 32)
	addRoute(node, "boot-a", "call-001", later)
	ambiguous := route(1, start, "ambiguous-host")
	ambiguous.EgressTrunk = "ambiguous-operator"
	ambiguous.ProfileSHA256 = strings.Repeat("ef", 32)
	addRoute(node, "boot-a", "call-002", ambiguous)
	addRoute(node, "boot-a", "call-003", route(2, start, "prior-host"))
	latest := route(1, start+1, "latest-host")
	latest.ProfileSHA256 = strings.Repeat("12", 32)
	addRoute(node, "boot-a", "call-003", latest)
	addRoute(node, "boot-b", "call-001", route(1, start, "different-boot"))
	addRoute(other, "boot-a", "call-001", route(4, start, "different-node"))
	addMedia := func(call string, attempt uint32, mos uint32) {
		t.Helper()
		fact := mediatrace.Attempt{Number: attempt, ObservedUS: start, NGSessionSHA256: strings.Repeat("a", 64),
			Ingress: mediatrace.Direction{RTCP: &mediatrace.Counters{Packets: 1}, Quality: &mediatrace.RTCPQuality{ReporterSSRC: 1, ReportedSourceSSRC: 2, Samples: 1, MOSTenths: mos}},
			Egress:  mediatrace.Direction{RTP: &mediatrace.Counters{Packets: 1, Errors: int64(attempt - 1)}}}
		if call == "call-001" && attempt == 2 {
			fact.Egress.ReceivedAudioCodec = "opus/48000/2"
		}
		data, err := json.Marshal(fact)
		if err != nil {
			t.Fatal(err)
		}
		exec(`INSERT INTO luminor.call_media_attempt(node,boot,logical_call,attempt,observed_us,facts) VALUES($1,'boot-a',$2,$3,$4,$5)`, node, call, fact.Number, fact.ObservedUS, data)
	}
	refusal, err := json.Marshal(mediatrace.Attempt{Number: 1, ObservedUS: start,
		OfferRefusal: mediatrace.OfferRefusalTranscodingQuota})
	if err != nil {
		t.Fatal(err)
	}
	exec(`INSERT INTO luminor.call_media_attempt(node,boot,logical_call,attempt,observed_us,facts)
		VALUES ($1,'boot-a','call-001',1,$2,$3)`, node, start, refusal)
	addMedia("call-001", 2, 43)
	addMedia("call-002", 1, 20)
	addMedia("call-003", 2, 30)

	makeToken := func(role string) string {
		t.Helper()
		username := node + "-" + role
		var user int64
		if err := pool.QueryRow(ctx, `INSERT INTO luminor.users(username,password_hash,role_name) VALUES($1,'$argon2id$fixture',$2) RETURNING id`, username, role).Scan(&user); err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { _, _ = pool.Exec(context.Background(), "DELETE FROM luminor.users WHERE id=$1", user) })
		secret := sha256.Sum256([]byte(username))
		token := base64.RawURLEncoding.EncodeToString(secret[:])
		digest := sha256.Sum256([]byte(token))
		exec("INSERT INTO luminor.sessions(token_hash,user_id,expires_at) VALUES($1,$2,now()+interval '1 hour')", digest[:], user)
		return token
	}
	operator, viewer := makeToken("operator"), makeToken("viewer")
	router := chi.NewRouter()
	registerCallIntelligence(router.With(requirePermission(auth.Store{Pool: pool}, "siptrace:read")), pool)
	params := url.Values{"from": {from.Format(time.RFC3339)}, "to": {to.Format(time.RFC3339)}, "node": {node}}
	request := func(path, query, token string, status int) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest(http.MethodGet, "/api/v1/call-intelligence/calls"+path+"?"+query, nil)
		if token != "" {
			req.Header.Set("Authorization", "Bearer "+token)
		}
		rec := httptest.NewRecorder()
		router.ServeHTTP(rec, req)
		if rec.Code != status {
			t.Fatalf("HTTP %d want %d: %s", rec.Code, status, rec.Body.String())
		}
		if rec.Header().Get("Cache-Control") != "no-store" || status != 200 && rec.Header().Get("Content-Disposition") != "" {
			t.Fatalf("unexpected cache or attachment: %v", rec.Header())
		}
		return rec
	}
	request("/export", params.Encode(), "", 401)
	request("/export", params.Encode(), viewer, 403)
	request("/export", params.Encode()+"&after=", operator, 400)
	request("/export", params.Encode()+"&after=unknown", operator, 400)
	request("/export", params.Encode()+"&node=duplicate", operator, 400)

	traceQuery := url.Values{"node": {node}, "boot": {"boot-a"}, "logical_call": {"call-001"}}
	request("/media", traceQuery.Encode(), "", 401)
	request("/media", traceQuery.Encode(), viewer, 403)
	var media callMediaResult
	if err := json.Unmarshal(request("/media", traceQuery.Encode(), operator, 200).Body.Bytes(), &media); err != nil ||
		len(media.Attempts) != 2 || media.Truncated || media.Attempts[0].Number != 1 || media.Attempts[1].Number != 2 ||
		media.Attempts[0].OfferRefusal != mediatrace.OfferRefusalTranscodingQuota || media.Attempts[0].NGSessionSHA256 != "" ||
		media.Attempts[0].Ingress.RTP != nil || media.Attempts[0].Egress.RTP != nil ||
		media.Attempts[1].Egress.RTP == nil || media.Attempts[1].Egress.RTP.Errors != 1 ||
		media.Attempts[0].Egress.ReceivedAudioCodec != "" || media.Attempts[1].Egress.ReceivedAudioCodec != "opus/48000/2" {
		t.Fatalf("unexpected media trace: %+v (%v)", media, err)
	}
	rtcpQuery := url.Values{"node": {node}, "boot": {"boot-a"}, "logical_call": {"call-001"}, "attempt": {"1"}}
	request("/media/rtcp", rtcpQuery.Encode(), operator, 404)
	missingMedia := url.Values{"node": {node}, "boot": {"boot-a"}, "logical_call": {"missing"}}
	request("/media", missingMedia.Encode(), operator, 404)
	request("/routing", traceQuery.Encode(), "", 401)
	request("/routing", traceQuery.Encode(), viewer, 403)
	var trace callRoutingTraceResult
	if err := json.Unmarshal(request("/routing", traceQuery.Encode(), operator, 200).Body.Bytes(), &trace); err != nil ||
		len(trace.Attempts) != 3 || trace.Truncated || trace.Attempts[1] != success {
		t.Fatalf("unexpected routing trace: %+v (%v)", trace, err)
	}
	if observed := trace.Attempts[0].Evaluation; observed == nil ||
		!slices.Equal(observed.Excluded, first.Evaluation.Excluded) || !slices.Equal(observed.Passed, first.Evaluation.Passed) {
		t.Fatalf("first attempt evaluation was not returned: %+v", observed)
	}
	emptyQuery := url.Values{"node": {node}, "boot": {"boot-a"}, "logical_call": {"no-start"}}
	if err := json.Unmarshal(request("/media", emptyQuery.Encode(), operator, 200).Body.Bytes(), &media); err != nil ||
		media.Attempts == nil || len(media.Attempts) != 0 || media.Truncated {
		t.Fatalf("unexpected media trace for a call without observations: %+v (%v)", media, err)
	}
	exec(`INSERT INTO luminor.call_media_attempt(node,boot,logical_call,attempt,observed_us,facts)
		SELECT node,boot,'call-099',n,observed_us,jsonb_set(facts,'{attempt}',to_jsonb(n))
		FROM luminor.call_media_attempt CROSS JOIN generate_series(1,$2::int) AS n
		WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`, node, callIntelligencePageSize+1)
	limitedMedia := url.Values{"node": {node}, "boot": {"boot-a"}, "logical_call": {"call-099"}}
	if err := json.Unmarshal(request("/media", limitedMedia.Encode(), operator, 200).Body.Bytes(), &media); err != nil ||
		!media.Truncated || len(media.Attempts) != callIntelligencePageSize ||
		media.Attempts[0].Number != 1 || media.Attempts[len(media.Attempts)-1].Number != callIntelligencePageSize {
		t.Fatalf("unexpected truncated media trace: %+v (%v)", media, err)
	}
	if err := json.Unmarshal(request("/routing", emptyQuery.Encode(), operator, 200).Body.Bytes(), &trace); err != nil ||
		trace.Attempts == nil || len(trace.Attempts) != 0 {
		t.Fatalf("unexpected routing trace for a call without observations: %+v (%v)", trace, err)
	}

	readExport := func(want int) [][]string {
		t.Helper()
		rec := request("/export", params.Encode(), operator, 200)
		if rec.Header().Get("Content-Disposition") != `attachment; filename="luminor-cdr-periodo.csv"` || rec.Header().Get("Content-Type") != "text/csv; charset=utf-8" {
			t.Fatalf("unexpected success headers: %v", rec.Header())
		}
		if want == 101 && !strings.Contains(rec.Body.String(), "\"'=literal\r\ncomma,quote\"\"\"") {
			t.Fatal("formula defense, embedded CRLF or quoting lost")
		}
		rows, err := csv.NewReader(rec.Body).ReadAll()
		if err != nil || len(rows) != want+1 || !slices.Equal(rows[0], callExportColumns) {
			t.Fatalf("unexpected CSV (%v): %d rows", err, len(rows))
		}
		return rows[1:]
	}
	rows := readExport(101)
	lookup := func(boot, call string) map[string]string {
		t.Helper()
		for _, row := range rows {
			if row[1] == boot && row[2] == call {
				values := make(map[string]string, len(callExportColumns))
				for i, field := range callExportColumns {
					values[field] = row[i]
				}
				return values
			}
		}
		t.Fatalf("missing row %s/%s", boot, call)
		return nil
	}
	assert := func(row map[string]string, want map[string]string) {
		t.Helper()
		for field, value := range want {
			if row[field] != value {
				t.Fatalf("column %s: got %q want %q", field, row[field], value)
			}
		}
	}
	assert(lookup("boot-a", "call-001"), map[string]string{"node": node, "search_started_utc": "2050-12-01T00:00:00.123456Z",
		"state": "ended", "setup_us": "0", "billable_us": "0", "pdd_us": "", "answer_sip_code": "200", "final_sip_code": "200",
		"observed_egress_attempts": "2", "successful_egress_attempt_count": "1", "successful_egress_attempt": "2",
		"routing_basis": "successful_egress", "routing_attempt": "2", "next_hop_host": "successful-host", "routing_retry_sip_code": "503",
		"ingress_trunk": "entry", "route_rule": "rule", "route_group": "group", "routing_strategy": "priority", "next_hop_port": "5060",
		"media_profile": "default", "requested_media_engine": "standard", "media_attempt": "2", "ingress_mos_tenths": "43",
		"ingress_loss_percent": "0", "ingress_jitter_ms": "0", "egress_mos_tenths": "", "egress_loss_percent": "",
		"selected_egress_trunk": "selected-operator", "configuration_profile_sha256": strings.Repeat("ab", 32), "media_relay_mode": "w2"})
	assert(lookup("boot-a", "call-002"), map[string]string{"successful_egress_attempt_count": "2", "successful_egress_attempt": "", "routing_basis": "", "next_hop_host": "", "media_attempt": "", "selected_egress_trunk": "", "configuration_profile_sha256": ""})
	assert(lookup("boot-a", "call-003"), map[string]string{"successful_egress_attempt_count": "0", "routing_basis": "latest_observed", "routing_attempt": "1", "next_hop_host": "latest-host", "media_attempt": "", "selected_egress_trunk": "", "configuration_profile_sha256": strings.Repeat("12", 32)})
	assert(lookup("boot-b", "call-001"), map[string]string{"successful_egress_attempt_count": "1", "next_hop_host": "different-boot", "media_attempt": "", "selected_egress_trunk": "", "configuration_profile_sha256": ""})
	assert(lookup("boot-a", "'=literal\ncomma,quote\""), map[string]string{"state": "unknown", "observation_lost_utc": "2050-12-01T00:00:00.123456Z", "observed_egress_attempts": "0", "successful_egress_attempt_count": "0"})
	var page callSearchPage
	if err := json.Unmarshal(request("", params.Encode(), operator, 200).Body.Bytes(), &page); err != nil || len(page.Calls) != callIntelligencePageSize {
		t.Fatalf("search page (%v): %d", err, len(page.Calls))
	}
	for i, call := range page.Calls {
		if rows[i][0] != call.Identity.Node || rows[i][1] != call.Identity.Boot || rows[i][3] != callExportInstant(&call.SearchStartedUS) || rows[i][4] != call.Overview.State {
			t.Fatalf("base search/export order or state mismatch at %d", i)
		}
	}
	params.Set("final_sip_code", "200")
	filtered := readExport(1)
	if filtered[0][2] != "call-001" || filtered[0][1] != "boot-a" {
		t.Fatal("final SIP filter included attempts or another generation")
	}
	params.Del("final_sip_code")
	exec(`INSERT INTO luminor.commercial_session(node,boot,logical_call)
		SELECT $1,'boot-a','more-' || n::text FROM generate_series(1,900) n`, node)
	exec(`INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		SELECT node,boot,logical_call,'',0,'cdr.started',$2,1 FROM luminor.commercial_session WHERE node=$1 AND logical_call LIKE 'more-%'`, node, start)
	request("/export", params.Encode(), operator, 413)
	exec(`DELETE FROM luminor.cdr_milestone WHERE node=$1 AND logical_call='more-900'`, node)
	readExport(1000)
	setMediaFact := func(field string, value int64) {
		t.Helper()
		exec(`UPDATE luminor.call_media_attempt SET facts=jsonb_set(facts,ARRAY[$2::text],to_jsonb($3::bigint))
			WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`, node, field, value)
	}
	setMediaFact("attempt", 99)
	request("/media", traceQuery.Encode(), operator, 503)
	request("/export", params.Encode(), operator, 503)
	setMediaFact("attempt", 2)
	setMediaFact("observed_us", start+1)
	request("/media", traceQuery.Encode(), operator, 503)
	request("/export", params.Encode(), operator, 503)
	setMediaFact("observed_us", start)
	request("/media", traceQuery.Encode(), operator, 200)
	readExport(1000)
	var completeFact []byte
	if err := pool.QueryRow(ctx, `SELECT facts FROM luminor.call_media_attempt
		WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`, node).Scan(&completeFact); err != nil {
		t.Fatal(err)
	}
	const replaceFact = `UPDATE luminor.call_media_attempt SET facts=$2
		WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`
	exec(replaceFact, node, strings.Replace(string(refusal), `"attempt":1`, `"attempt":2`, 1))
	request("/export", params.Encode(), operator, 503)
	exec(replaceFact, node, completeFact)
	readExport(1000)
	// Both readers reject facts that disagree with the persisted identity.
	exec(`UPDATE luminor.call_routing_attempt SET facts=jsonb_set(facts,'{attempt}','99') WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`, node)
	request("/export", params.Encode(), operator, 503)
	request("/routing", traceQuery.Encode(), operator, 503)
	exec(`UPDATE luminor.call_routing_attempt SET facts=jsonb_set(jsonb_set(facts,'{attempt}',to_jsonb(attempt)),'{observed_us}',to_jsonb(observed_us + 1))
		WHERE node=$1 AND boot='boot-a' AND logical_call='call-001' AND attempt=2`, node)
	request("/export", params.Encode(), operator, 503)
	request("/routing", traceQuery.Encode(), operator, 503)
}

func TestCallExportConsistentSnapshot(t *testing.T) {
	dsn := os.Getenv("LUMINOR_LAB_CALL_INTELLIGENCE_DSN")
	if dsn == "" {
		t.Skip("provide a private PostgreSQL database migrated through Call Intelligence")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		t.Fatal(err)
	}
	config.MaxConns = 4
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(pool.Close)
	var entropy [8]byte
	if _, err := rand.Read(entropy[:]); err != nil {
		t.Fatal(err)
	}
	node := "export-snapshot-" + hex.EncodeToString(entropy[:])
	for _, table := range []string{"commercial_session", "cdr_milestone", "call_routing_attempt"} {
		table := table
		t.Cleanup(func() {
			cleanup, cancel := context.WithTimeout(context.Background(), time.Second)
			defer cancel()
			if _, err := pool.Exec(cleanup, "DELETE FROM luminor."+table+" WHERE node=$1", node); err != nil {
				t.Errorf("remove snapshot fixture from %s: %v", table, err)
			}
		})
	}
	start := time.Date(2050, time.December, 1, 0, 0, 0, 0, time.UTC).UnixMicro()
	if _, err := pool.Exec(ctx, `INSERT INTO luminor.commercial_session(node,boot,logical_call) VALUES($1,'boot','call')`, node); err != nil {
		t.Fatal(err)
	}
	if _, err := pool.Exec(ctx, `INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
		VALUES($1,'boot','call','',0,'cdr.started',$2,1)`, node, start); err != nil {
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
	if _, err := writer.Exec(ctx, `LOCK TABLE luminor.call_routing_attempt IN ACCESS EXCLUSIVE MODE`); err != nil {
		t.Fatal(err)
	}
	scope := callSearchScope{FromUS: start, ToUS: start + 1000, Node: node}
	type exportResult struct {
		data []byte
		err  error
	}
	result := make(chan exportResult, 1)
	readerCtx, stopReader := context.WithCancel(ctx)
	defer stopReader()
	go func() {
		data, err := exportCallIntelligence(readerCtx, pool, scope)
		result <- exportResult{data, err}
	}()
	// Block the secondary query, after the initial summary has established its snapshot.
	waitCtx, stopWait := context.WithTimeout(ctx, 2*time.Second)
	defer stopWait()
	ticker := time.NewTicker(10 * time.Millisecond)
	defer ticker.Stop()
	for {
		var blocked bool
		if err := pool.QueryRow(waitCtx, `SELECT EXISTS (
			SELECT 1 FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'
			AND $1=ANY(pg_blocking_pids(pid)) AND query LIKE 'WITH page AS MATERIALIZED%'
		)`, writerPID).Scan(&blocked); err != nil {
			t.Fatalf("observe export waiting: %v", err)
		}
		if blocked {
			break
		}
		select {
		case early := <-result:
			t.Fatalf("export completed before writer commit: %v", early.err)
		case <-waitCtx.Done():
			t.Fatal("export did not block in enrichment query")
		case <-ticker.C:
		}
	}
	route := routingtrace.Attempt{Number: 1, ObservedUS: start + 1, Ingress: "entry", Route: "rule", Strategy: "direct", Host: "new-host"}
	data, err := json.Marshal(route)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := writer.Exec(ctx, `INSERT INTO luminor.call_routing_attempt(node,boot,logical_call,attempt,observed_us,facts)
		VALUES($1,'boot','call',1,$2,$3)`, node, route.ObservedUS, data); err != nil {
		t.Fatal(err)
	}
	if _, err := writer.Exec(ctx, `INSERT INTO luminor.cdr_milestone(node,boot,logical_call,leg,attempt,phase,observed_us,sip_response,producer_sequence)
		VALUES($1,'boot','call','egress',1,'cdr.ended',$2,200,2),($1,'boot','call','',0,'cdr.answered',$2,200,3)`, node, start+1); err != nil {
		t.Fatal(err)
	}
	if err := writer.Commit(ctx); err != nil {
		t.Fatal(err)
	}
	read := func(result exportResult) []string {
		t.Helper()
		if result.err != nil {
			t.Fatal(result.err)
		}
		rows, err := csv.NewReader(strings.NewReader(string(result.data))).ReadAll()
		if err != nil || len(rows) != 2 {
			t.Fatalf("unexpected CSV (%v): %d rows", err, len(rows))
		}
		return rows[1]
	}
	select {
	case old := <-result:
		row := read(old)
		if row[4] != "establishing" || row[17] != "0" || row[19] != "" || row[25] != "" {
			t.Fatal("export mixed snapshots")
		}
	case <-ctx.Done():
		t.Fatal("export did not finish after commit")
	}
	data, err = exportCallIntelligence(ctx, pool, scope)
	row := read(exportResult{data, err})
	if row[4] != "answered" || row[17] != "1" || row[19] != "successful_egress" || row[25] != "new-host" {
		t.Fatal("new export missed committed changes")
	}
}
