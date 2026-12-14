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
		id, encoded, err := encode(event)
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
		return tx.Commit(ctx)
	}
}
