//go:build linux

package cdrspool

import (
	"bytes"
	"context"
	"crypto/sha256"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// PostgresSink stores CDR records in PostgreSQL. The session row is a unique projection
// anchor. Recognized CDR events also project observed facts in the same transaction.
func PostgresSink(pool *pgxpool.Pool, schema string) Sink {
	events := pgx.Identifier{schema, "cdr_event"}.Sanitize()
	sessions := pgx.Identifier{schema, "commercial_session"}.Sanitize()
	milestones := pgx.Identifier{schema, "cdr_milestone"}.Sanitize()
	return func(ctx context.Context, event Event) error {
		if !validObservedNumbers(event) {
			return ErrInvalid
		}
		// The raw event stays byte-compatible with older receivers. The
		// numbers live in the restricted, indexed call-start projection.
		legacy := event
		legacy.OriginNumber, legacy.DestinationNumber = "", ""
		id, encoded, err := encode(legacy)
		if err != nil {
			return err
		}
		payload := encoded[sha256.Size:]
		fact, err := decodeMilestone(event)
		if err != nil {
			return err
		}

		tx, err := pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
		if err != nil {
			return err
		}
		defer tx.Rollback(ctx)
		if _, err := tx.Exec(ctx, "SET LOCAL synchronous_commit = on"); err != nil {
			return err
		}

		tag, err := tx.Exec(ctx, "INSERT INTO "+events+" (id, payload) VALUES ($1, $2) ON CONFLICT (id) DO NOTHING", id, payload)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			// READ COMMITTED gives this statement a fresh snapshot, including
			// an insert that committed while ON CONFLICT waited for its key.
			var accepted []byte
			if err := tx.QueryRow(ctx, "SELECT payload FROM "+events+" WHERE id = $1", id).Scan(&accepted); err != nil {
				return err
			}
			if !bytes.Equal(accepted, payload) {
				return ErrConflict
			}
		}

		if _, err := tx.Exec(ctx, "INSERT INTO "+sessions+" (node, boot, logical_call) VALUES ($1, $2, $3) "+
			"ON CONFLICT (node, boot, logical_call) DO NOTHING",
			event.Identity.Node, event.Identity.Boot, event.Identity.Call); err != nil {
			return err
		}
		if fact != nil {
			if err := storeMilestone(ctx, tx, milestones, event, *fact); err != nil {
				return err
			}
		}
		if event.OriginNumber != "" || event.DestinationNumber != "" {
			tag, err := tx.Exec(ctx, "UPDATE "+milestones+" SET "+
				"origin_number=COALESCE(origin_number,NULLIF($4,'')), "+
				"destination_number=COALESCE(destination_number,NULLIF($5,'')) "+
				"WHERE node=$1 AND boot=$2 AND logical_call=$3 AND leg='' AND attempt=0 AND phase='cdr.started' "+
				"AND (origin_number IS NULL OR $4='' OR origin_number=$4) "+
				"AND (destination_number IS NULL OR $5='' OR destination_number=$5)",
				event.Identity.Node, event.Identity.Boot, event.Identity.Call, event.OriginNumber, event.DestinationNumber)
			if err != nil {
				return err
			}
			if tag.RowsAffected() != 1 {
				return ErrConflict
			}
		}
		return tx.Commit(ctx)
	}
}
