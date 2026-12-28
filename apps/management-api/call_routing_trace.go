package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/routingtrace"
)

type callRoutingTraceResult struct {
	Attempts  []routingtrace.Attempt `json:"attempts"`
	Truncated bool                   `json:"truncated"`
}

func callRoutingTrace(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id, _, valid := parseCallIntelligenceQuery(r.URL.RawQuery)
		if !valid || r.URL.Query().Has("after") {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call identity"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		result, err := loadCallRoutingTrace(ctx, pool, id)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "call not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "routing trace unavailable"})
		default:
			jsonResponse(w, http.StatusOK, result)
		}
	}
}

func loadCallRoutingTrace(ctx context.Context, pool *pgxpool.Pool, id callIntelligenceIdentity) (callRoutingTraceResult, error) {
	result := callRoutingTraceResult{Attempts: []routingtrace.Attempt{}}
	if pool == nil {
		return result, errors.New("database unavailable")
	}
	rows, err := pool.Query(ctx, `SELECT r.attempt, r.observed_us, r.facts
		FROM luminor.commercial_session AS c
		LEFT JOIN luminor.call_routing_attempt AS r ON
		    (r.node,r.boot,r.logical_call)=(c.node,c.boot,c.logical_call)
		WHERE (c.node,c.boot,c.logical_call)=($1,$2,$3)
		ORDER BY r.attempt LIMIT $4`, id.Node, id.Boot, id.Call, callIntelligencePageSize+1)
	if err != nil {
		return result, err
	}
	defer rows.Close()
	found := false
	for rows.Next() {
		found = true
		var number, observed *int64
		var raw []byte
		if err := rows.Scan(&number, &observed, &raw); err != nil {
			return result, err
		}
		if number == nil {
			continue
		}
		observation, err := decodeRetainedRoutingAttempt(raw, *number, observed)
		if err != nil {
			return result, err
		}
		result.Attempts = append(result.Attempts, observation)
	}
	if rows.Err() != nil {
		return result, rows.Err()
	}
	if !found {
		return result, pgx.ErrNoRows
	}
	if len(result.Attempts) > callIntelligencePageSize {
		result.Attempts = result.Attempts[:callIntelligencePageSize]
		result.Truncated = true
	}
	return result, nil
}

func decodeRetainedRoutingAttempt(raw []byte, number int64, observed *int64) (routingtrace.Attempt, error) {
	var attempt routingtrace.Attempt
	if json.Unmarshal(raw, &attempt) != nil || !attempt.Valid() || int64(attempt.Number) != number ||
		observed == nil || attempt.ObservedUS != *observed {
		return routingtrace.Attempt{}, errors.New("invalid retained routing observation")
	}
	return attempt, nil
}
