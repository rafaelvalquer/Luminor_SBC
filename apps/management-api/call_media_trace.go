package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

type callMediaResult struct {
	Attempts  []mediatrace.Attempt `json:"attempts"`
	Truncated bool                 `json:"truncated"`
}

func callMediaTrace(pool *pgxpool.Pool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		id, _, valid := parseCallIntelligenceQuery(r.URL.RawQuery)
		if !valid || r.URL.Query().Has("after") {
			jsonResponse(w, http.StatusBadRequest, map[string]string{"error": "invalid call identity"})
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 2*time.Second)
		defer cancel()
		result, err := loadCallMediaTrace(ctx, pool, id)
		switch {
		case errors.Is(err, pgx.ErrNoRows):
			jsonResponse(w, http.StatusNotFound, map[string]string{"error": "call not found"})
		case err != nil:
			jsonResponse(w, http.StatusServiceUnavailable, map[string]string{"error": "media observations unavailable"})
		default:
			jsonResponse(w, http.StatusOK, result)
		}
	}
}

func loadCallMediaTrace(ctx context.Context, pool *pgxpool.Pool, id callIntelligenceIdentity) (callMediaResult, error) {
	result := callMediaResult{Attempts: []mediatrace.Attempt{}}
	if pool == nil {
		return result, errors.New("database unavailable")
	}
	var data []byte
	err := pool.QueryRow(ctx, `SELECT COALESCE(
		(SELECT jsonb_agg(m.facts ORDER BY m.attempt)
		 FROM (SELECT attempt, facts
		       FROM luminor.call_media_attempt
		       WHERE (node,boot,logical_call)=($1,$2,$3)
		       ORDER BY attempt LIMIT $4) AS m), '[]'::jsonb)
		FROM luminor.commercial_session
		WHERE (node,boot,logical_call)=($1,$2,$3)`,
		id.Node, id.Boot, id.Call, callIntelligencePageSize+1).Scan(&data)
	if err != nil {
		return result, err
	}
	if err := json.Unmarshal(data, &result.Attempts); err != nil {
		return result, err
	}
	for index, attempt := range result.Attempts {
		if !attempt.Valid() || index > 0 && attempt.Number <= result.Attempts[index-1].Number {
			return result, errors.New("invalid retained media observation")
		}
	}
	if len(result.Attempts) > callIntelligencePageSize {
		result.Attempts = result.Attempts[:callIntelligencePageSize]
		result.Truncated = true
	}
	return result, nil
}
