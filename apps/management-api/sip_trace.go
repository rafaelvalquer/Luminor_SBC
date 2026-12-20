package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	sipTracePageSize             = 100
	sipTraceMilestoneLimit       = 64
	sipTraceExportMessageLimit   = 1000
	sipTraceExportMilestoneLimit = 256
)

var sipTraceID = regexp.MustCompile(`^[a-f0-9]{64}$`)

type sipTraceSummary struct {
	ID      string `json:"id"`
	Node    string `json:"node"`
	FirstUS int64  `json:"first_us"`
	LastUS  int64  `json:"last_us"`
	Partial bool   `json:"partial"`
}

type sipTraceMessage struct {
	ID         int64               `json:"id,string"`
	ObservedUS int64               `json:"observed_us"`
	Leg        string              `json:"leg"`
	Direction  string              `json:"direction"`
	Attempt    *int32              `json:"attempt"`
	Method     string              `json:"method"`
	CSeq       int64               `json:"cseq"`
	Status     *int16              `json:"status"`
	Diagnostic *sipTraceDiagnostic `json:"diagnostic,omitempty"`
}

type sipTraceDiagnostic struct {
	Transport string `json:"transport"`
	SIPBytes  int32  `json:"sip_bytes"`
}

type sipTraceMilestone struct {
	Attempt    int64  `json:"attempt"`
	Phase      string `json:"phase"`
	ObservedUS int64  `json:"observed_us"`
	Status     *int16 `json:"status"`
}

func traceCursor(value string) (int64, string, bool) {
	if value == "" {
		return 0, "", true
	}
	stamp, key, ok := strings.Cut(value, ":")
	observed, err := strconv.ParseInt(stamp, 10, 64)
	return observed, key, ok && err == nil && observed > 0 && key != ""
}

func registerSIPTraces(router chi.Router, pool *pgxpool.Pool) {
	router.Get("/api/v1/sip-traces", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		timestamp, key, valid := traceCursor(r.URL.Query().Get("before"))
		if !valid || (key != "" && !sipTraceID.MatchString(key)) {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid cursor"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		result, next, err := listSIPTraces(ctx, pool, timestamp, key)
		if err != nil {
			traceUnavailable(w)
			return
		}
		jsonResponse(w, http.StatusOK, map[string]any{"traces": result, "next": next})
	})
	router.Get("/api/v1/sip-traces/{id}", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id := chi.URLParam(r, "id")
		if !sipTraceID.MatchString(id) {
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "trace not found"})
			return
		}
		stamp, key, valid := traceCursor(r.URL.Query().Get("after"))
		var messageID int64
		if key != "" {
			var err error
			messageID, err = strconv.ParseInt(key, 10, 64)
			valid = valid && err == nil && messageID > 0
		}
		if !valid {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid cursor"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		detail, err := getSIPTrace(ctx, pool, id, stamp, messageID)
		respondSIPTrace(w, detail, err, false)
	})
	router.Get("/api/v1/sip-traces/{id}/export", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id := chi.URLParam(r, "id")
		if !sipTraceID.MatchString(id) {
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "trace not found"})
			return
		}
		if r.URL.RawQuery != "" {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "export does not accept query parameters"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		detail, err := exportSIPTrace(ctx, pool, id)
		respondSIPTrace(w, detail, err, true)
	})
}

func respondSIPTrace(w http.ResponseWriter, detail sipTraceDetail, err error, export bool) {
	switch {
	case errors.Is(err, errTraceExpired):
		jsonResponse(w, http.StatusGone, map[string]string{"error": "trace expired"})
	case errors.Is(err, pgx.ErrNoRows):
		jsonResponse(w, http.StatusNotFound, map[string]string{"error": "trace not found"})
	case errors.Is(err, errTraceExportLimit):
		jsonResponse(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "trace exceeds export limits"})
	case err != nil:
		traceUnavailable(w)
	default:
		if export {
			w.Header().Set("Content-Disposition", `attachment; filename="luminor-sip-trace.json"`)
		}
		jsonResponse(w, http.StatusOK, detail)
	}
}

func traceUnavailable(w http.ResponseWriter) {
	jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "SIP traces unavailable"})
}

func listSIPTraces(ctx context.Context, pool *pgxpool.Pool, stamp int64, id string) ([]sipTraceSummary, string, error) {
	if pool == nil {
		return nil, "", errors.New("database unavailable")
	}
	rows, err := pool.Query(ctx, `SELECT id,node,first_us,last_us,partial FROM luminor.sip_trace
		WHERE ($1::bigint = 0 OR (first_us, id) < ($1, $2))
		ORDER BY first_us DESC, id DESC LIMIT $3`, stamp, id, sipTracePageSize+1)
	if err != nil {
		return nil, "", err
	}
	defer rows.Close()
	result := make([]sipTraceSummary, 0)
	for rows.Next() {
		var t sipTraceSummary
		if err := rows.Scan(&t.ID, &t.Node, &t.FirstUS, &t.LastUS, &t.Partial); err != nil {
			return nil, "", err
		}
		result = append(result, t)
	}
	if err := rows.Err(); err != nil {
		return nil, "", err
	}
	var next string
	if len(result) > sipTracePageSize {
		result = result[:sipTracePageSize]
		last := result[len(result)-1]
		next = fmt.Sprintf("%d:%s", last.FirstUS, last.ID)
	}
	return result, next, nil
}

var (
	errTraceExpired     = errors.New("SIP trace expired")
	errTraceExportLimit = errors.New("SIP trace exceeds export limits")
)

type sipTraceDetail struct {
	Trace      sipTraceSummary     `json:"trace"`
	Messages   []sipTraceMessage   `json:"messages"`
	Milestones []sipTraceMilestone `json:"milestones"`
	Next       string              `json:"next"`
}

func getSIPTrace(ctx context.Context, pool *pgxpool.Pool, id string, stamp, messageID int64) (sipTraceDetail, error) {
	return readSIPTrace(ctx, pool, id, stamp, messageID, false)
}

func exportSIPTrace(ctx context.Context, pool *pgxpool.Pool, id string) (sipTraceDetail, error) {
	return readSIPTrace(ctx, pool, id, 0, 0, true)
}

func readSIPTrace(ctx context.Context, pool *pgxpool.Pool, id string, stamp, messageID int64, export bool) (sipTraceDetail, error) {
	var result sipTraceDetail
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
	var boot string
	t := &result.Trace
	err = tx.QueryRow(ctx, `SELECT id,node,boot,first_us,last_us,partial FROM luminor.sip_trace WHERE id=$1`, id).
		Scan(&t.ID, &t.Node, &boot, &t.FirstUS, &t.LastUS, &t.Partial)
	if errors.Is(err, pgx.ErrNoRows) {
		var expired bool
		if e := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM luminor.sip_trace_expired WHERE id=$1)`, id).Scan(&expired); e != nil {
			return result, e
		}
		if expired {
			return result, errTraceExpired
		}
	}
	if err != nil {
		return result, err
	}
	messageLimit, milestoneLimit := sipTracePageSize, sipTraceMilestoneLimit
	if export {
		messageLimit = sipTraceExportMessageLimit
		// Fetch one extra milestone so the export can reject an incomplete snapshot.
		milestoneLimit = sipTraceExportMilestoneLimit + 1
	}
	rows, err := tx.Query(ctx, `SELECT id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes
		FROM luminor.sip_trace_message WHERE trace_id=$1 AND (observed_us,id) > ($2,$3)
		ORDER BY observed_us,id LIMIT $4`, id, stamp, messageID, messageLimit+1)
	if err != nil {
		return result, err
	}
	result.Messages, err = pgx.CollectRows(rows, func(row pgx.CollectableRow) (sipTraceMessage, error) {
		var m sipTraceMessage
		var transport *string
		var sipBytes *int32
		err := row.Scan(&m.ID, &m.ObservedUS, &m.Leg, &m.Direction, &m.Attempt, &m.Method, &m.CSeq, &m.Status, &transport, &sipBytes)
		if transport != nil && sipBytes != nil {
			m.Diagnostic = &sipTraceDiagnostic{Transport: *transport, SIPBytes: *sipBytes}
		}
		return m, err
	})
	if err != nil {
		return result, err
	}
	if result.Messages == nil {
		result.Messages = []sipTraceMessage{}
	}
	if len(result.Messages) > messageLimit {
		if export {
			return sipTraceDetail{}, errTraceExportLimit
		}
		result.Messages = result.Messages[:messageLimit]
		last := result.Messages[len(result.Messages)-1]
		result.Next = fmt.Sprintf("%d:%d", last.ObservedUS, last.ID)
	}
	rows, err = tx.Query(ctx, `SELECT attempt,phase,observed_us,sip_response FROM luminor.cdr_milestone
		WHERE node=$1 AND boot=$2 AND logical_call=$3 AND (attempt=0 OR phase='cdr.ended')
		ORDER BY observed_us,attempt,phase,leg LIMIT $4`, t.Node, boot, id, milestoneLimit)
	if err != nil {
		return result, err
	}
	result.Milestones, err = pgx.CollectRows(rows, func(row pgx.CollectableRow) (sipTraceMilestone, error) {
		var m sipTraceMilestone
		err := row.Scan(&m.Attempt, &m.Phase, &m.ObservedUS, &m.Status)
		return m, err
	})
	if err != nil {
		return result, err
	}
	if result.Milestones == nil {
		result.Milestones = []sipTraceMilestone{}
	}
	if export && len(result.Milestones) > sipTraceExportMilestoneLimit {
		return sipTraceDetail{}, errTraceExportLimit
	}
	return result, tx.Commit(ctx)
}
