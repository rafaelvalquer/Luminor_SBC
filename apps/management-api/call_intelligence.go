package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"net/url"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const callIntelligencePageSize = 64

type callIntelligenceIdentity struct {
	Node string `json:"node"`
	Boot string `json:"boot"`
	Call string `json:"logical_call"`
}

type callIntelligenceOverview struct {
	State             string `json:"state"`
	StartedUS         *int64 `json:"started_us"`
	ProgressedUS      *int64 `json:"progressed_us"`
	AnsweredUS        *int64 `json:"answered_us"`
	EndedUS           *int64 `json:"ended_us"`
	ObservationLostUS *int64 `json:"observation_lost_us"`
	SetupUS           *int64 `json:"setup_us"`
	TotalUS           *int64 `json:"total_us"`
	BillableUS        *int64 `json:"billable_us"`
	PDDUS             *int64 `json:"pdd_us"`
	AnswerSIPCode     *int16 `json:"answer_sip_code"`
	FinalSIPCode      *int16 `json:"final_sip_code"`
}

type callIntelligenceMilestone struct {
	Phase       string `json:"phase"`
	ObservedUS  int64  `json:"observed_us"`
	SIPResponse *int16 `json:"sip_response"`
}

type callIntelligenceCursor struct {
	Leg     string `json:"leg"`
	Attempt int64  `json:"attempt"`
}

type callIntelligenceScope struct {
	Leg        string                      `json:"leg"`
	Attempt    int64                       `json:"attempt"`
	Milestones []callIntelligenceMilestone `json:"milestones"`
}

type callIntelligenceTrace struct {
	ID      string `json:"id"`
	Partial bool   `json:"partial"`
}

type callIntelligenceDetail struct {
	Identity          callIntelligenceIdentity    `json:"identity"`
	Overview          callIntelligenceOverview    `json:"overview"`
	Milestones        []callIntelligenceMilestone `json:"milestones"`
	Legs              []callIntelligenceScope     `json:"legs"`
	Attempts          []callIntelligenceScope     `json:"attempts"`
	SIPTrace          *callIntelligenceTrace      `json:"sip_trace"`
	Next              string                      `json:"next"`
	OriginNumber      *string                     `json:"origin_number,omitempty"`
	DestinationNumber *string                     `json:"destination_number,omitempty"`
}

// The durable CDR uses non-empty UTF-8 identifiers of up to 128 bytes.
// Query parameters allow round trips even for historical keys with path separators.
func validCallIntelligenceKey(value string) bool {
	return value != "" && len(value) <= 128 && utf8.ValidString(value) && !strings.ContainsRune(value, 0)
}

func parseCallIntelligenceQuery(raw string) (callIntelligenceIdentity, callIntelligenceCursor, bool) {
	var id callIntelligenceIdentity
	var cursor callIntelligenceCursor
	if len(raw) > 4096 {
		return id, cursor, false
	}
	params, err := url.ParseQuery(raw)
	if err != nil {
		return id, cursor, false
	}
	for key, values := range params {
		if len(values) != 1 || (key != "node" && key != "boot" && key != "logical_call" && key != "after") {
			return id, cursor, false
		}
	}
	id = callIntelligenceIdentity{Node: params.Get("node"), Boot: params.Get("boot"), Call: params.Get("logical_call")}
	if !validCallIntelligenceKey(id.Node) || !validCallIntelligenceKey(id.Boot) || !validCallIntelligenceKey(id.Call) {
		return id, cursor, false
	}
	if value := params.Get("after"); value != "" {
		decoded, err := base64.RawURLEncoding.DecodeString(value)
		if err != nil || json.Unmarshal(decoded, &cursor) != nil ||
			!validCallIntelligenceKey(cursor.Leg) || cursor.Attempt < 0 || cursor.Attempt > math.MaxUint32 {
			return id, cursor, false
		}
	}
	return id, cursor, true
}

func registerCallIntelligence(router chi.Router, pool *pgxpool.Pool) {
	registerCallIntelligenceSearch(router, pool)
	router.Get("/api/v1/call-intelligence/calls/routing", callRoutingTrace(pool))
	router.Get("/api/v1/call-intelligence/calls/media", callMediaTrace(pool))
	router.Get("/api/v1/call-intelligence/calls/media/rtcp", callRTCPHistory(pool))
	router.Get("/api/v1/call-intelligence/calls/detail", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id, cursor, valid := parseCallIntelligenceQuery(r.URL.RawQuery)
		if !valid {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call identity or cursor"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		detail, err := getCallIntelligence(ctx, pool, id, cursor)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "call not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "call intelligence unavailable"})
		default:
			jsonResponse(w, http.StatusOK, detail)
		}
	})
}

const callIntelligencePhasesSQL = `('cdr.started','cdr.progressed','cdr.answered','cdr.ended','cdr.observation_lost')`

func getCallIntelligence(ctx context.Context, pool *pgxpool.Pool, id callIntelligenceIdentity, cursor callIntelligenceCursor) (callIntelligenceDetail, error) {
	result := callIntelligenceDetail{
		Identity: id, Milestones: []callIntelligenceMilestone{},
		Legs: []callIntelligenceScope{}, Attempts: []callIntelligenceScope{},
	}
	if pool == nil {
		return result, errors.New("database unavailable")
	}
	tx, err := pool.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly, IsoLevel: pgx.RepeatableRead})
	if err != nil {
		return result, err
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()

	var traceID *string
	var partial *bool
	err = tx.QueryRow(ctx, `SELECT trace.id, trace.partial, start.origin_number, start.destination_number
		FROM luminor.commercial_session AS c
		LEFT JOIN luminor.sip_trace AS trace ON
		    trace.id=c.logical_call AND trace.node=c.node AND trace.boot=c.boot
		LEFT JOIN luminor.cdr_milestone AS start ON
		    (start.node,start.boot,start.logical_call)=(c.node,c.boot,c.logical_call)
		    AND start.leg='' AND start.attempt=0 AND start.phase='cdr.started'
		WHERE c.node=$1 AND c.boot=$2 AND c.logical_call=$3`, id.Node, id.Boot, id.Call).
		Scan(&traceID, &partial, &result.OriginNumber, &result.DestinationNumber)
	if err != nil {
		return result, err
	}
	if traceID != nil && partial != nil {
		result.SIPTrace = &callIntelligenceTrace{ID: *traceID, Partial: *partial}
	}

	rows, err := tx.Query(ctx, `SELECT phase, observed_us, sip_response
		FROM luminor.cdr_milestone
		WHERE node=$1 AND boot=$2 AND logical_call=$3 AND leg='' AND attempt=0
		  AND phase IN `+callIntelligencePhasesSQL+`
		ORDER BY observed_us, producer_sequence, phase`, id.Node, id.Boot, id.Call)
	if err != nil {
		return result, err
	}
	milestones, err := pgx.CollectRows(rows, func(row pgx.CollectableRow) (callIntelligenceMilestone, error) {
		var m callIntelligenceMilestone
		err := row.Scan(&m.Phase, &m.ObservedUS, &m.SIPResponse)
		return m, err
	})
	if err != nil {
		return result, err
	}
	result.Milestones = append(result.Milestones, milestones...)
	result.Overview = summarizeCallIntelligence(result.Milestones)

	// Page by whole leg/attempt groups so a retry's start and finish stay together.
	rows, err = tx.Query(ctx, `WITH page AS (
		SELECT leg, attempt
		FROM luminor.cdr_milestone
		WHERE node=$1 AND boot=$2 AND logical_call=$3 AND leg<>''
		  AND (leg,attempt)>($4,$5) AND phase IN `+callIntelligencePhasesSQL+`
		GROUP BY leg,attempt ORDER BY leg,attempt LIMIT $6
	) SELECT m.leg,m.attempt,m.phase,m.observed_us,m.sip_response
		FROM page JOIN luminor.cdr_milestone AS m USING (leg,attempt)
		WHERE m.node=$1 AND m.boot=$2 AND m.logical_call=$3
		  AND m.phase IN `+callIntelligencePhasesSQL+`
		ORDER BY m.leg,m.attempt,m.observed_us,m.producer_sequence,m.phase`,
		id.Node, id.Boot, id.Call, cursor.Leg, cursor.Attempt, callIntelligencePageSize+1)
	if err != nil {
		return result, err
	}
	defer rows.Close()
	scopes := make([]callIntelligenceScope, 0, callIntelligencePageSize+1)
	for rows.Next() {
		var leg string
		var attempt int64
		var m callIntelligenceMilestone
		if err := rows.Scan(&leg, &attempt, &m.Phase, &m.ObservedUS, &m.SIPResponse); err != nil {
			return result, err
		}
		last := len(scopes) - 1
		if last < 0 || leg != scopes[last].Leg || attempt != scopes[last].Attempt {
			scopes = append(scopes, callIntelligenceScope{Leg: leg, Attempt: attempt})
			last++
		}
		scopes[last].Milestones = append(scopes[last].Milestones, m)
	}
	if err := rows.Err(); err != nil {
		return result, err
	}
	if len(scopes) > callIntelligencePageSize {
		scopes = scopes[:callIntelligencePageSize]
		last := scopes[len(scopes)-1]
		value, err := json.Marshal(callIntelligenceCursor{Leg: last.Leg, Attempt: last.Attempt})
		if err != nil {
			return result, err
		}
		result.Next = base64.RawURLEncoding.EncodeToString(value)
	}
	for _, scope := range scopes {
		if scope.Attempt == 0 {
			result.Legs = append(result.Legs, scope)
		} else {
			result.Attempts = append(result.Attempts, scope)
		}
	}
	return result, tx.Commit(ctx)
}

func summarizeCallIntelligence(milestones []callIntelligenceMilestone) callIntelligenceOverview {
	overview := callIntelligenceOverview{State: "unknown"}
	var activeStage *int64
	for _, m := range milestones {
		switch m.Phase {
		case "cdr.started":
			overview.StartedUS = &m.ObservedUS
		case "cdr.progressed":
			overview.ProgressedUS = &m.ObservedUS
		case "cdr.answered":
			overview.AnsweredUS = &m.ObservedUS
			overview.AnswerSIPCode = m.SIPResponse
		case "cdr.ended":
			overview.EndedUS = &m.ObservedUS
			overview.FinalSIPCode = m.SIPResponse
		case "cdr.observation_lost":
			overview.ObservationLostUS = &m.ObservedUS
		}
	}
	switch {
	case overview.EndedUS != nil:
		overview.State = "ended"
		if overview.AnsweredUS == nil && overview.FinalSIPCode != nil {
			if *overview.FinalSIPCode == 487 {
				overview.State = "canceled"
			} else if *overview.FinalSIPCode >= 300 && *overview.FinalSIPCode != 481 {
				// A 481 can also be the BYE response when the answer milestone is missing.
				overview.State = "failed"
			}
		}
	case overview.AnsweredUS != nil:
		overview.State, activeStage = "answered", overview.AnsweredUS
	case overview.ProgressedUS != nil:
		overview.State, activeStage = "progressing", overview.ProgressedUS
	case overview.StartedUS != nil:
		overview.State, activeStage = "establishing", overview.StartedUS
	}
	if activeStage != nil && overview.ObservationLostUS != nil && *overview.ObservationLostUS >= *activeStage {
		overview.State = "unknown"
	}
	overview.SetupUS = observedCallDuration(overview.StartedUS, overview.AnsweredUS)
	overview.TotalUS = observedCallDuration(overview.StartedUS, overview.EndedUS)
	if overview.StartedUS == nil || overview.SetupUS != nil {
		overview.BillableUS = observedCallDuration(overview.AnsweredUS, overview.EndedUS)
	}
	// CDR has no reliable initial INVITE/180–183 transaction pair for PDD.
	return overview
}

func observedCallDuration(start, end *int64) *int64 {
	if start == nil || end == nil || *end < *start || (*start < 0 && *end > math.MaxInt64+*start) {
		return nil
	}
	duration := *end - *start
	return &duration
}
