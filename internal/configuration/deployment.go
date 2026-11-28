package configuration

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

var ErrDeploymentUnavailable = errors.New("revision requires approval or another deployment is unresolved")

type Deployment struct {
	ID                 int64     `json:"id"`
	RevisionID         int64     `json:"revision_id"`
	PreviousRevisionID *int64    `json:"previous_revision_id,omitempty"`
	ValidationID       int64     `json:"validation_id"`
	Operation          string    `json:"operation"`
	Status             string    `json:"status"`
	RestartAuthorized  bool      `json:"restart_authorized"`
	RequestedAt        time.Time `json:"requested_at"`
}

func (s Store) RequestDeployment(ctx context.Context, revision, actor int64, operation string, restart bool) (Deployment, error) {
	var deployment Deployment
	tx, err := s.Pool.Begin(ctx)
	if err != nil {
		return deployment, err
	}
	defer tx.Rollback(ctx)
	// Serialize requests against deployment state transitions made by the worker.
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(1279872329, 4)`); err != nil {
		return deployment, err
	}
	err = tx.QueryRow(ctx, `
		WITH latest_validation AS (
			SELECT id, result FROM luminor.configuration_validations
			WHERE revision_id = $1 ORDER BY id DESC LIMIT 1
		), requested AS (
			INSERT INTO luminor.configuration_deployments
				(revision_id, previous_revision_id, actor_id, validation_id, operation, restart_authorized)
			SELECT $1, (SELECT revision_id FROM luminor.configuration_deployments
				WHERE status = 'applied' ORDER BY id DESC LIMIT 1), $2, id, $3, $4 FROM latest_validation
			WHERE result = 'approved' AND ($3 = 'publish' OR EXISTS (
				SELECT 1 FROM luminor.configuration_deployments WHERE revision_id = $1 AND status = 'applied'
			))
			ON CONFLICT DO NOTHING
			RETURNING id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT $2, 'config.' || operation || '.requested', revision_id FROM requested
		)
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		FROM requested`, revision, actor, operation, restart).
		Scan(&deployment.ID, &deployment.RevisionID, &deployment.PreviousRevisionID, &deployment.ValidationID,
			&deployment.Operation, &deployment.Status, &deployment.RestartAuthorized, &deployment.RequestedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrDeploymentUnavailable
	}
	if err != nil {
		return deployment, err
	}
	return deployment, tx.Commit(ctx)
}
