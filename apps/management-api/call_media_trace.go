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
	rows, err := pool.Query(ctx, `SELECT m.attempt, m.observed_us, m.facts
		FROM luminor.commercial_session AS c
		LEFT JOIN LATERAL (
		    SELECT attempt, observed_us, facts FROM luminor.call_media_attempt
		    WHERE (node,boot,logical_call)=(c.node,c.boot,c.logical_call)
		    ORDER BY attempt LIMIT $4
		) AS m ON true
		WHERE (c.node,c.boot,c.logical_call)=($1,$2,$3)
		ORDER BY m.attempt`, id.Node, id.Boot, id.Call, callIntelligencePageSize+1)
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
		attempt, err := decodeRetainedMediaAttempt(raw, *number, observed)
		if err != nil {
			return result, err
		}
		result.Attempts = append(result.Attempts, attempt)
	}
	if err := rows.Err(); err != nil {
		return result, err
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

func decodeRetainedMediaAttempt(raw []byte, number int64, observed *int64) (mediatrace.Attempt, error) {
	var attempt mediatrace.Attempt
	if json.Unmarshal(raw, &attempt) != nil || !attempt.Valid() || int64(attempt.Number) != number ||
		observed == nil || attempt.ObservedUS != *observed {
		return mediatrace.Attempt{}, errors.New("invalid retained media observation")
	}
	return attempt, nil
}
