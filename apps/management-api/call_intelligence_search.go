package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strconv"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/callnumbers"
)

const callSearchWindow = 31 * 24 * time.Hour
const callSearchAnchorSQL = "COALESCE(start.search_started_us,start.observed_us)"

type callSearchScope struct {
	FromUS      int64  `json:"from_us"`
	ToUS        int64  `json:"to_us"`
	Node        string `json:"node,omitempty"`
	Final       int16  `json:"final_sip_code,omitempty"`
	Origin      string `json:"origin_number,omitempty"`
	Destination string `json:"destination_number,omitempty"`
}

type callSearchPosition struct {
	StartedUS int64                    `json:"started_us"`
	Identity  callIntelligenceIdentity `json:"identity"`
}

type callSearchCursor struct {
	Scope    callSearchScope    `json:"scope"`
	Position callSearchPosition `json:"position"`
}

type callSearchSummary struct {
	SearchStartedUS   int64                    `json:"search_started_us"`
	Identity          callIntelligenceIdentity `json:"identity"`
	Overview          callIntelligenceOverview `json:"overview"`
	OriginNumber      *string                  `json:"origin_number,omitempty"`
	DestinationNumber *string                  `json:"destination_number,omitempty"`
}

type callSearchPage struct {
	Calls []callSearchSummary `json:"calls"`
	Next  string              `json:"next"`
}

func parseCallSearchQuery(raw string) (callSearchScope, *callSearchPosition, bool) {
	scope, position, valid := parseCallSearchQueryWithCursor(raw, true)
	// The routing admissions endpoint shares the period parser but does not
	// query logical CDR numbers.
	if !valid || scope.Origin != "" || scope.Destination != "" {
		return callSearchScope{}, nil, false
	}
	return scope, position, true
}

func parseCallSearchQueryWithCursor(raw string, allowCursor bool) (callSearchScope, *callSearchPosition, bool) {
	if len(raw) > 8192 {
		return callSearchScope{}, nil, false
	}
	params, err := url.ParseQuery(raw)
	if err != nil {
		return callSearchScope{}, nil, false
	}
	for key, values := range params {
		if len(values) != 1 {
			return callSearchScope{}, nil, false
		}
		switch key {
		case "from", "to", "node", "final_sip_code", "origin_number", "destination_number":
		case "after":
			if !allowCursor {
				return callSearchScope{}, nil, false
			}
		default:
			return callSearchScope{}, nil, false
		}
	}
	scope, valid := parseCallSearchPeriod(params)
	if !valid {
		return callSearchScope{}, nil, false
	}
	scope.Node = params.Get("node")
	if params.Has("node") && !validCallIntelligenceKey(scope.Node) {
		return callSearchScope{}, nil, false
	}
	if params.Has("final_sip_code") {
		value := params.Get("final_sip_code")
		code, err := strconv.ParseUint(value, 10, 16)
		if err != nil || len(value) != 3 || code < 200 || code > 699 {
			return callSearchScope{}, nil, false
		}
		scope.Final = int16(code)
	}
	for _, filter := range []struct {
		key    string
		number *string
	}{{"origin_number", &scope.Origin}, {"destination_number", &scope.Destination}} {
		if params.Has(filter.key) {
			number, valid := callnumbers.Normalize(params.Get(filter.key))
			if !valid {
				return callSearchScope{}, nil, false
			}
			*filter.number = number
		}
	}

	value := params.Get("after")
	if value == "" {
		return scope, nil, true
	}
	rawCursor, err := base64.RawURLEncoding.Strict().DecodeString(value)
	var cursor callSearchCursor
	if err != nil || json.Unmarshal(rawCursor, &cursor) != nil || cursor.Scope != scope {
		return callSearchScope{}, nil, false
	}
	position := cursor.Position
	id := position.Identity
	if !validCallIntelligenceKey(id.Node) || !validCallIntelligenceKey(id.Boot) || !validCallIntelligenceKey(id.Call) ||
		position.StartedUS < scope.FromUS || position.StartedUS >= scope.ToUS || (scope.Node != "" && scope.Node != id.Node) {
		return callSearchScope{}, nil, false
	}
	return scope, &position, true
}

func parseCallSearchPeriod(params url.Values) (callSearchScope, bool) {
	from, firstErr := time.Parse(time.RFC3339, params.Get("from"))
	to, lastErr := time.Parse(time.RFC3339, params.Get("to"))
	if firstErr != nil || lastErr != nil || !from.Before(to) || to.Sub(from) > callSearchWindow ||
		from.Nanosecond()%1000 != 0 || to.Nanosecond()%1000 != 0 {
		return callSearchScope{}, false
	}
	return callSearchScope{FromUS: from.UnixMicro(), ToUS: to.UnixMicro()}, true
}

func registerCallIntelligenceSearch(router chi.Router, pool *pgxpool.Pool) {
	router.Get("/api/v1/call-intelligence/calls/export", callIntelligenceExport(pool))
	router.Get("/api/v1/call-intelligence/calls/nodes", callIntelligenceNodes(pool))
	router.Get("/api/v1/call-intelligence/calls", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		scope, position, valid := parseCallSearchQueryWithCursor(r.URL.RawQuery, true)
		if !valid {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call search interval, filters or cursor"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		result, err := searchCallIntelligence(ctx, pool, scope, position)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "call intelligence unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, result)
	})
}

func callIntelligenceNodes(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if len(r.URL.RawQuery) > 8192 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call search interval"})
			return
		}
		params, err := url.ParseQuery(r.URL.RawQuery)
		period, valid := parseCallSearchPeriod(params)
		if err != nil || !valid || len(params) != 2 ||
			len(params["from"]) != 1 || len(params["to"]) != 1 {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call search interval"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		nodes, err := readCallIntelligenceNodes(ctx, pool, period)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "call intelligence unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, struct {
			Nodes []string `json:"nodes"`
		}{Nodes: nodes})
	}
}

func readCallIntelligenceNodes(ctx context.Context, pool *pgxpool.Pool, period callSearchScope) ([]string, error) {
	if pool == nil {
		return nil, errors.New("database unavailable")
	}
	rows, err := pool.Query(ctx, `SELECT DISTINCT start.node FROM luminor.cdr_milestone AS start
		WHERE start.leg='' AND start.attempt=0 AND start.phase='cdr.started'
		  AND `+callSearchAnchorSQL+` >= $1 AND `+callSearchAnchorSQL+` < $2
		ORDER BY start.node`, period.FromUS, period.ToUS)
	if err != nil {
		return nil, err
	}
	nodes, err := pgx.CollectRows(rows, pgx.RowTo[string])
	if nodes == nil && err == nil {
		nodes = []string{}
	}
	return nodes, err
}

// Page on the first observed session start, even if its milestone is corrected.
// Sessions without a start remain
// accessible by exact identity.
func callSearchPageSQL(scope callSearchScope, position *callSearchPosition, limit int) (string, []any) {
	args := []any{scope.FromUS, scope.ToUS, limit}
	probe := ""
	if scope.Node != "" {
		args = append(args, scope.Node)
		probe += " AND start.node=$" + strconv.Itoa(len(args))
	}
	if position != nil {
		first := len(args) + 1
		id := position.Identity
		if scope.Node == "" {
			args = append(args, position.StartedUS, id.Node, id.Boot, id.Call)
			probe += fmt.Sprintf(" AND (%s,start.node,start.boot,start.logical_call)<($%d,$%d,$%d,$%d)", callSearchAnchorSQL, first, first+1, first+2, first+3)
		} else {
			args = append(args, position.StartedUS, id.Boot, id.Call)
			probe += fmt.Sprintf(" AND (%s,start.boot,start.logical_call)<($%d,$%d,$%d)", callSearchAnchorSQL, first, first+1, first+2)
		}
	}
	if scope.Final != 0 {
		args = append(args, scope.Final)
		probe += ` AND (SELECT ending.sip_response FROM luminor.cdr_milestone AS ending
			WHERE ending.node=start.node AND ending.boot=start.boot AND ending.logical_call=start.logical_call
			  AND ending.leg='' AND ending.attempt=0 AND ending.phase='cdr.ended')=$` + strconv.Itoa(len(args))
	}
	if scope.Origin != "" {
		args = append(args, scope.Origin)
		probe += " AND start.origin_number=$" + strconv.Itoa(len(args))
	}
	if scope.Destination != "" {
		args = append(args, scope.Destination)
		probe += " AND start.destination_number=$" + strconv.Itoa(len(args))
	}
	return `WITH page AS MATERIALIZED (
		SELECT start.node,start.boot,start.logical_call,` + callSearchAnchorSQL + ` AS anchor_us,
		       start.origin_number,start.destination_number
		FROM luminor.cdr_milestone AS start
		WHERE start.leg='' AND start.attempt=0 AND start.phase='cdr.started'
		  AND ` + callSearchAnchorSQL + ` >= $1 AND ` + callSearchAnchorSQL + ` < $2` + probe + `
		ORDER BY anchor_us DESC,start.node DESC,start.boot DESC,start.logical_call DESC
		LIMIT $3
	)`, args
}

func callSearchSQL(scope callSearchScope, position *callSearchPosition, limit int) (string, []any) {
	page, args := callSearchPageSQL(scope, position, limit)
	return page + `
	SELECT page.node,page.boot,page.logical_call,page.anchor_us,page.origin_number,page.destination_number,m.phase,m.observed_us,m.sip_response
	FROM page JOIN luminor.cdr_milestone AS m
	  ON m.node=page.node AND m.boot=page.boot AND m.logical_call=page.logical_call
	WHERE m.leg='' AND m.attempt=0 AND m.phase IN ` + callIntelligencePhasesSQL + `
	ORDER BY page.anchor_us DESC,page.node DESC,page.boot DESC,page.logical_call DESC,m.phase`, args
}

func searchCallIntelligence(ctx context.Context, pool *pgxpool.Pool, scope callSearchScope, position *callSearchPosition) (callSearchPage, error) {
	result := callSearchPage{Calls: make([]callSearchSummary, 0, callIntelligencePageSize)}
	if pool == nil {
		return result, errors.New("database unavailable")
	}

	var err error
	result.Calls, err = readCallSearchSummaries(ctx, pool, scope, position, callIntelligencePageSize+1)
	if err != nil {
		return result, err
	}
	if len(result.Calls) > callIntelligencePageSize {
		result.Calls = result.Calls[:callIntelligencePageSize]
		last := result.Calls[len(result.Calls)-1]
		next := callSearchCursor{Scope: scope, Position: callSearchPosition{last.SearchStartedUS, last.Identity}}
		rawCursor, err := json.Marshal(next)
		if err != nil {
			return result, err
		}
		result.Next = base64.RawURLEncoding.EncodeToString(rawCursor)
	}
	return result, nil
}

type callSearchQuerier interface {
	Query(context.Context, string, ...any) (pgx.Rows, error)
}

func readCallSearchSummaries(ctx context.Context, querier callSearchQuerier, scope callSearchScope, position *callSearchPosition, limit int) ([]callSearchSummary, error) {
	result := make([]callSearchSummary, 0, limit)
	query, args := callSearchSQL(scope, position, limit)
	rows, err := querier.Query(ctx, query, args...)
	if err != nil {
		return result, err
	}
	defer rows.Close()

	var current callSearchPosition
	var origin, destination *string
	var milestones []callIntelligenceMilestone
	flush := func() {
		result = append(result, callSearchSummary{
			SearchStartedUS: current.StartedUS, Identity: current.Identity, Overview: summarizeCallIntelligence(milestones),
			OriginNumber: origin, DestinationNumber: destination,
		})
		milestones = milestones[:0]
	}
	for rows.Next() {
		var row callSearchPosition
		var rowOrigin, rowDestination *string
		var m callIntelligenceMilestone
		if err := rows.Scan(&row.Identity.Node, &row.Identity.Boot, &row.Identity.Call, &row.StartedUS,
			&rowOrigin, &rowDestination, &m.Phase, &m.ObservedUS, &m.SIPResponse); err != nil {
			return result, err
		}
		if len(milestones) != 0 && current != row {
			flush()
		}
		current = row
		origin, destination = rowOrigin, rowDestination
		milestones = append(milestones, m)
	}
	if err := rows.Err(); err != nil {
		return result, err
	}
	if len(milestones) != 0 {
		flush()
	}
	return result, nil
}
