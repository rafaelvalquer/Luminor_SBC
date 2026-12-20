//go:build linux

package cdrspool

import (
	"context"
	"encoding/hex"
	"errors"
	"strconv"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/rafaelvalquer/Luminor_SBC/internal/mediatrace"
)

// ServeRTCPJournalAdmission accepts packet-only HEP v3 requests from the
// private same-UID socket. All attribution evidence comes from the W2 table.
func ServeRTCPJournalAdmission(ctx context.Context, path, node string, captureID uint32, pool *pgxpool.Pool, schema string) error {
	if pool == nil {
		return ErrInvalid
	}
	return serveRTCPAdmission(ctx, path, node, captureID, rtcpW2Sink(pool, schema, node), true)
}

func rtcpWindowConflictPredicate(schema, node, session string) string {
	windows := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	conflicts := pgx.Identifier{schema, "call_media_rtcp_window_conflict"}.Sanitize()
	return "EXISTS (SELECT FROM " + conflicts + " c WHERE c.node=" + node + " AND split_part(c.record,'|',6)=" + session +
		" UNION ALL SELECT FROM " + windows + " w WHERE w.node=" + node + " AND split_part(w.record,'|',6)=" + session +
		" AND EXISTS (SELECT FROM " + conflicts + " c WHERE (c.node,c.boot,c.logical_call,c.attempt)=" +
		"(w.node,w.boot,w.logical_call,w.attempt)))"
}

func rtcpW2Sink(pool *pgxpool.Pool, schema, node string) rtcpObservationStore {
	project := rtcpObservationProjector(schema, true)
	checkConflict := "SELECT " + rtcpWindowConflictPredicate(schema, "$1", "$2")
	windows := pgx.Identifier{schema, "call_media_rtcp_window"}.Sanitize()
	// A recycled digest may identify many completed calls. Seed on the native
	// incarnation, expanding the entire attempt even when its other receipts
	// disagree. A cut without an opening or closing witness of its creation
	// remains a potential competitor of the same generation.
	candidatePrefix := "WITH candidates AS MATERIALIZED (SELECT DISTINCT r.boot,r.logical_call,r.attempt FROM " + windows +
		" r WHERE r.node=$1 AND split_part(r.record,'|',6)=$2"
	candidateSuffix := " ORDER BY r.boot,r.logical_call,r.attempt LIMIT " +
		strconv.Itoa(maxRTCPAdmissionWindows/2+1) + ") " +
		"SELECT c.boot,c.logical_call,c.attempt,w.serial,w.record FROM candidates c CROSS JOIN LATERAL " +
		"(SELECT serial,record FROM " + windows + " WHERE (node,boot,logical_call,attempt)=($1,c.boot,c.logical_call,c.attempt)" +
		" ORDER BY serial LIMIT $3) w ORDER BY c.boot,c.logical_call,c.attempt,w.serial LIMIT $3"
	findIncarnation := candidatePrefix + " AND split_part(r.record,'|',9)=$4 AND " +
		"(split_part(r.record,'|',12)=$5 OR (split_part(r.record,'|',8)='cut' AND NOT EXISTS " +
		"(SELECT FROM " + windows + " witness WHERE (witness.node,witness.boot,witness.logical_call,witness.attempt)=" +
		"(r.node,r.boot,r.logical_call,r.attempt) AND split_part(witness.record,'|',6)=$2" +
		" AND split_part(witness.record,'|',9)=$4 AND split_part(witness.record,'|',8) IN ('open','close'))))" + candidateSuffix
	findHistory := candidatePrefix + candidateSuffix
	return func(ctx context.Context, observation mediatrace.RTCPObservation, intervals []mediatrace.RTCPAttemptInterval) error {
		if len(intervals) != 0 || observation.Path == nil || observation.Path.Epoch <= 0 {
			return ErrInvalid
		}
		tx, err := pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.RepeatableRead})
		if err != nil {
			return err
		}
		defer tx.Rollback(ctx)
		if _, err := tx.Exec(ctx, "SET LOCAL synchronous_commit=on"); err != nil {
			return err
		}
		session := hex.EncodeToString(observation.SessionKey[:])
		var conflict bool
		if err := tx.QueryRow(ctx, checkConflict, node, session).Scan(&conflict); err != nil {
			return err
		}
		if conflict {
			return ErrConflict
		}
		path := observation.Path
		witnessed, err := readRTCPW2Bindings(ctx, tx, findIncarnation, node, session,
			hex.EncodeToString(path.Generation[:]), strconv.FormatInt(path.CreatedUS, 10))
		if err != nil {
			return err
		}
		if len(witnessed) == 0 {
			// Without an incarnation witness, keep the bounded historical
			// checks for absent, stale, and still-unwitnessed observations.
			// A later journal replay can satisfy the exact lookup regardless
			// of how many unrelated historical attempts have accumulated.
			witnessed, err = readRTCPW2Bindings(ctx, tx, findHistory, node, session)
			if err != nil {
				return err
			}
			if len(witnessed) == 0 {
				return ErrRTCPParentUnverified
			}
		}
		resolved, err := rtcpMonologueIntervals(witnessed, observation, node)
		if err != nil {
			return err
		}
		write := func(ctx context.Context, insert, compare string, args ...any) error {
			return writeImmutableFact(ctx, tx, insert, compare, args...)
		}
		if err := project(ctx, observation, resolved, write); err != nil {
			if errors.Is(err, mediatrace.ErrRTCPUnmatched) && awaitingRTCPW2Incarnation(observation, witnessed) {
				return ErrRTCPParentUnverified
			}
			return err
		}
		return tx.Commit(ctx)
	}
}

// An absent later incarnation can be waiting for journal replay even when
// older attempts with its digest are already complete. Retry only with both
// time and same-daemon epoch progression. A gap within a known incarnation
// is not evidence of a new call. Capture's queue age bounds the retry.
func awaitingRTCPW2Incarnation(observation mediatrace.RTCPObservation, witnessed []rtcpAdmissionBinding) bool {
	path := observation.Path
	if path == nil || path.CreatedUS < 1_000_000 || path.CreatedUS > observation.ObservedUS ||
		observation.ObservedUS > rtcpWindowMaxUS || path.Source == path.Destination ||
		path.Generation == ([16]byte{}) {
		return false
	}
	generation := hex.EncodeToString(path.Generation[:])
	sameDaemon := false
	for _, window := range witnessed {
		if path.CreatedUS <= window.EndUS {
			return false
		}
		if window.Generation != generation {
			continue
		}
		if path.CreatedUS == window.CreatedUS || path.Epoch <= window.Epoch {
			return false
		}
		sameDaemon = true
	}
	return sameDaemon
}

func readRTCPW2Bindings(ctx context.Context, tx pgx.Tx, query, node, session string, incarnation ...any) ([]rtcpAdmissionBinding, error) {
	args := append([]any{node, session, maxRTCPAdmissionWindows + 1}, incarnation...)
	rows, err := tx.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	type receiptRecord struct {
		Boot, Call      string
		Attempt, Serial int64
		Record          string
	}
	records, err := pgx.CollectRows(rows, pgx.RowToStructByPos[receiptRecord])
	if err != nil {
		return nil, err
	}
	if len(records) > maxRTCPAdmissionWindows {
		return nil, ErrRTCPParentUnverified
	}
	// The SQL supplies key order explicitly; no sorting can hide a gap.
	var bindings []rtcpAdmissionBinding
	for len(records) > 0 {
		first := records[0]
		var group []rtcpWindowReceipt
		for len(records) > 0 {
			record := records[0]
			if record.Boot != first.Boot || record.Call != first.Call || record.Attempt != first.Attempt {
				break
			}
			receipt, err := parseRTCPWindowLine([]byte(record.Record), node)
			if err != nil || receipt.identity.boot != record.Boot || receipt.identity.call != record.Call ||
				int64(receipt.identity.attempt) != record.Attempt || int64(receipt.sequence) != record.Serial || receipt.sequence == 0 {
				return nil, ErrInvalid
			}
			group = append(group, receipt)
			records = records[1:]
		}
		windows, err := coalesceRTCPWindowReceipts(group)
		if err != nil {
			return nil, ErrRTCPParentUnverified
		}
		bindings = append(bindings, windows...)
	}
	return bindings, nil
}
