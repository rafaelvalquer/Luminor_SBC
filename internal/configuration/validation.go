package configuration

import (
	"context"
	"time"
)

// OpenSIPSValidationTimeout covers compilation and the independent parser
// check, including the installed Standard/W2 capability checks.
const OpenSIPSValidationTimeout = 6 * time.Second

type Validation struct {
	ID         int64     `json:"id"`
	RevisionID int64     `json:"revision_id"`
	ActorID    *int64    `json:"actor_id,omitempty"`
	Result     string    `json:"result"`
	CheckedAt  time.Time `json:"checked_at"`
}

func (s Store) RecordValidation(ctx context.Context, revision, actor int64, result string) (Validation, error) {
	var entry Validation
	err := s.Pool.QueryRow(ctx, `
		WITH checked AS (
			INSERT INTO luminor.configuration_validations (revision_id, actor_id, result)
			VALUES ($1, $2, $3)
			RETURNING id, revision_id, actor_id, result, checked_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT actor_id, 'config.validate.' || result, revision_id FROM checked
		)
		SELECT id, revision_id, actor_id, result, checked_at FROM checked`, revision, actor, result).
		Scan(&entry.ID, &entry.RevisionID, &entry.ActorID, &entry.Result, &entry.CheckedAt)
	return entry, err
}

func (s Store) Validations(ctx context.Context, revision int64) ([]Validation, error) {
	entries := make([]Validation, 0)
	rows, err := s.Pool.Query(ctx, `
		SELECT id, revision_id, actor_id, result, checked_at FROM luminor.configuration_validations
		WHERE revision_id = $1 ORDER BY id DESC LIMIT 50`, revision)
	if err != nil {
		return entries, err
	}
	defer rows.Close()
	for rows.Next() {
		var entry Validation
		if err := rows.Scan(&entry.ID, &entry.RevisionID, &entry.ActorID, &entry.Result, &entry.CheckedAt); err != nil {
			return entries, err
		}
		entries = append(entries, entry)
	}
	return entries, rows.Err()
}
