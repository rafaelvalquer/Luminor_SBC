package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

type routingAdmissionResult struct {
	Node              string `json:"node"`
	Boot              string `json:"boot"`
	TransactionDigest string `json:"transaction_digest"`
	routingtrace.Admission
}

func routingAdmissions(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		scope, _, valid := parseCallSearchQuery(r.URL.RawQuery)
		if !valid || r.URL.Query().Has("after") || r.URL.Query().Has("final_sip_code") {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid routing admissions interval or filter"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		items, truncated, err := listRoutingAdmissions(ctx, pool, scope)
		if err != nil {
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "routing admissions unavailable"})
			return
		}
		jsonResponse(w, http.StatusOK, struct {
			Decisions []routingAdmissionResult `json:"decisions"`
			Truncated bool                     `json:"truncated"`
		}{items, truncated})
	}
}

func listRoutingAdmissions(ctx context.Context, pool *pgxpool.Pool, scope callSearchScope) ([]routingAdmissionResult, bool, error) {
	if pool == nil {
		return nil, false, errors.New("database unavailable")
	}
	rows, err := pool.Query(ctx, `SELECT node,boot,transaction_digest,facts FROM luminor.routing_admission
		WHERE observed_us >= $1 AND observed_us < $2 AND ($3 = '' OR node = $3)
		ORDER BY observed_us DESC,node,boot,transaction_digest LIMIT $4`,
		scope.FromUS, scope.ToUS, scope.Node, callIntelligencePageSize+1)
	if err != nil {
		return nil, false, err
	}
	defer rows.Close()
	items := []routingAdmissionResult{}
	for rows.Next() {
		var entry routingAdmissionResult
		var raw []byte
		if err := rows.Scan(&entry.Node, &entry.Boot, &entry.TransactionDigest, &raw); err != nil {
			return nil, false, err
		}
		if json.Unmarshal(raw, &entry.Admission) != nil || !entry.Admission.Valid() {
			return nil, false, errors.New("invalid retained admission observation")
		}
		items = append(items, entry)
	}
	if err := rows.Err(); err != nil {
		return nil, false, err
	}
	if len(items) > callIntelligencePageSize {
		return items[:callIntelligencePageSize], true, nil
	}
	return items, false, nil
}
