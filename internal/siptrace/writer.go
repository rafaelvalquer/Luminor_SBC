package siptrace

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const (
	maxTraceMessages = 1024
	pruneBatch       = 256
)

type Outcome string

const (
	Stored         Outcome = "stored"
	TraceLimit     Outcome = "trace_limit"
	IdentityReject Outcome = "identity_rejected"
)

type Store interface {
	Append(context.Context, Event) (Outcome, error)
	Prune(context.Context, time.Time, time.Duration) (int64, error)
}

type PostgresStore struct{ Pool *pgxpool.Pool }

type routeMark struct {
	leg     string
	attempt *int32
}

func (s PostgresStore) Append(ctx context.Context, event Event) (Outcome, error) {
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	// The trace row serializes admission and attempt assignment, even with multiple writers.
	var id string
	err = tx.QueryRow(ctx, `
INSERT INTO luminor.sip_trace AS t (id, node, boot, first_us, last_us)
SELECT $1, $2, $3, $4, $4 WHERE NOT EXISTS (SELECT 1 FROM luminor.sip_trace_expired WHERE id = $1)
ON CONFLICT (id) DO UPDATE SET first_us = LEAST(t.first_us, EXCLUDED.first_us), last_us = GREATEST(t.last_us, EXCLUDED.last_us)
WHERE t.node = EXCLUDED.node AND t.boot = EXCLUDED.boot RETURNING t.id`, event.ID, event.Node, event.Boot, event.ObservedUS).Scan(&id)
	if errors.Is(err, pgx.ErrNoRows) {
		return IdentityReject, nil
	}
	if err != nil {
		return "", err
	}
	// The INSERT can have waited for concurrent pruning of the same trace.
	// Read the tombstone in a new statement after the conflicting writer commits.
	var expired bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM luminor.sip_trace_expired WHERE id = $1)`, id).Scan(&expired); err != nil {
		return "", err
	}
	if expired {
		return IdentityReject, nil
	}
	var count int
	if err := tx.QueryRow(ctx, `SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id = $1`, id).Scan(&count); err != nil {
		return "", err
	}
	if count >= maxTraceMessages {
		if err := markPartial(ctx, tx, id); err != nil {
			return "", err
		}
		return TraceLimit, tx.Commit(ctx)
	}
	mark, err := classify(ctx, tx, event)
	if err != nil {
		return "", err
	}
	var dialog []byte
	if event.DialogKey != nil {
		dialog = event.DialogKey[:]
	}
	const standardInsert = `
INSERT INTO luminor.sip_trace_message
    (trace_id, observed_us, leg, direction, attempt, method, cseq, status, transaction_key, dialog_key)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)`
	const diagnosticInsert = `
INSERT INTO luminor.sip_trace_message
    (trace_id, observed_us, leg, direction, attempt, method, cseq, status, transaction_key, dialog_key,
     diagnostic_transport, diagnostic_sip_bytes)
VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)`
	stmt := standardInsert
	args := []any{id, event.ObservedUS, mark.leg, event.Direction, mark.attempt, event.Method,
		event.CSeq, event.Status, event.TransactionKey[:], dialog}
	if event.Diagnostic != nil {
		stmt = diagnosticInsert
		args = append(args, event.Diagnostic.Transport, event.Diagnostic.SIPBytes)
	}
	if _, err := tx.Exec(ctx, stmt, args...); err != nil {
		return "", err
	}
	if mark.leg == "unknown" {
		if err := markPartial(ctx, tx, id); err != nil {
			return "", err
		}
	} else if event.Method == "INVITE" && event.Status != nil && *event.Status >= 200 &&
		*event.Status < 300 && dialog != nil {
		if err := resolveEarlyACKs(ctx, tx, event, dialog, mark); err != nil {
			return "", err
		}
	}
	return Stored, tx.Commit(ctx)
}

func resolveEarlyACKs(ctx context.Context, tx pgx.Tx, event Event, dialog []byte, mark routeMark) error {
	ackDirection := "out"
	if event.Direction == "out" {
		ackDirection = "in"
	}
	resolved, err := tx.Exec(ctx, `
UPDATE luminor.sip_trace_message AS ack SET leg = $5, attempt = $6
WHERE ack.trace_id = $1 AND ack.dialog_key = $2 AND ack.cseq = $3
  AND ack.method = 'ACK' AND ack.status IS NULL AND ack.direction = $4 AND ack.leg = 'unknown'
  AND NOT EXISTS (
    SELECT 1 FROM luminor.sip_trace_message AS hint
    WHERE hint.trace_id = ack.trace_id AND hint.leg <> 'unknown'
      AND (hint.dialog_key = ack.dialog_key OR hint.transaction_key = ack.transaction_key)
      AND (hint.leg, hint.attempt) IS DISTINCT FROM ($5, $6)
  )`, event.ID, dialog, event.CSeq, ackDirection, mark.leg, mark.attempt)
	if err != nil || resolved.RowsAffected() == 0 {
		return err
	}
	// An admitted response implies the trace had room before the insert,
	// so the partial flag cannot have been set by a rejected over-limit append.
	_, err = tx.Exec(ctx, `
UPDATE luminor.sip_trace SET partial = EXISTS (
    SELECT 1 FROM luminor.sip_trace_message WHERE trace_id = $1 AND leg = 'unknown'
) WHERE id = $1 AND partial`, event.ID)
	return err
}

func classify(ctx context.Context, tx pgx.Tx, event Event) (routeMark, error) {
	unknown := routeMark{leg: "unknown"}
	if event.Direction == "unknown" {
		return unknown, nil
	}
	known, ambiguous, err := matchRoute(ctx, tx, event.ID, "transaction_key", event.TransactionKey[:])
	if err != nil || ambiguous {
		return unknown, err
	}
	if event.Initial {
		leg := "ingress"
		if event.Direction == "out" {
			leg = "egress"
		}
		if known.leg != "" {
			if known.leg != leg {
				return unknown, nil
			}
			return known, nil
		}
		if leg == "ingress" {
			return routeMark{leg: leg}, nil
		}
		var attempt int32
		err := tx.QueryRow(ctx, `SELECT COALESCE(max(attempt), 0) + 1 FROM luminor.sip_trace_message WHERE trace_id = $1`, event.ID).Scan(&attempt)
		return routeMark{leg: leg, attempt: &attempt}, err
	}
	if known.leg != "" {
		return known, nil
	}
	if event.DialogKey != nil {
		known, ambiguous, err = matchRoute(ctx, tx, event.ID, "dialog_key", event.DialogKey[:])
		if err != nil || ambiguous {
			return unknown, err
		}
		if known.leg != "" {
			return known, nil
		}
	}
	// A new request could establish another dialog on the same peer. Existing
	// dialog tags alone do not prove a match when no captured message used them.
	// Do not infer a route from a bare peer for messages with no transaction anchor.
	return unknown, nil
}

func matchRoute(ctx context.Context, tx pgx.Tx, id, column string, key []byte) (routeMark, bool, error) {
	query := `SELECT DISTINCT leg, attempt FROM luminor.sip_trace_message WHERE trace_id = $1 AND leg <> 'unknown' AND `
	switch column {
	case "transaction_key":
		query += "transaction_key = $2"
	case "dialog_key":
		query += "dialog_key = $2"
	default:
		return routeMark{}, false, errors.New("invalid SIP trace index lookup")
	}
	rows, err := tx.Query(ctx, query+" LIMIT 2", id, key)
	if err != nil {
		return routeMark{}, false, err
	}
	defer rows.Close()
	var mark routeMark
	if rows.Next() {
		if err := rows.Scan(&mark.leg, &mark.attempt); err != nil {
			return routeMark{}, false, err
		}
	}
	ambiguous := rows.Next()
	return mark, ambiguous, rows.Err()
}

func markPartial(ctx context.Context, tx pgx.Tx, id string) error {
	_, err := tx.Exec(ctx, `UPDATE luminor.sip_trace SET partial = true WHERE id = $1 AND NOT partial`, id)
	return err
}

func (s PostgresStore) Prune(ctx context.Context, now time.Time, retain time.Duration) (int64, error) {
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(ctx)
	result, err := tx.Exec(ctx, `
WITH batch AS (SELECT id FROM luminor.sip_trace WHERE last_us < $1 ORDER BY last_us, id FOR UPDATE SKIP LOCKED LIMIT $2),
removed AS (DELETE FROM luminor.sip_trace WHERE id IN (SELECT id FROM batch) RETURNING id)
INSERT INTO luminor.sip_trace_expired (id, expired_us) SELECT id, $3 FROM removed
ON CONFLICT (id) DO UPDATE SET expired_us = EXCLUDED.expired_us`, now.Add(-retain).UnixMicro(), pruneBatch, now.UnixMicro())
	if err != nil {
		return 0, err
	}
	if _, err := tx.Exec(ctx, `
WITH batch AS (SELECT id FROM luminor.sip_trace_expired WHERE expired_us < $1 ORDER BY expired_us, id FOR UPDATE SKIP LOCKED LIMIT $2)
DELETE FROM luminor.sip_trace_expired WHERE id IN (SELECT id FROM batch)`, now.Add(-24*time.Hour).UnixMicro(), pruneBatch); err != nil {
		return 0, err
	}
	return result.RowsAffected(), tx.Commit(ctx)
}
