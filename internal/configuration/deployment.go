package configuration

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

var ErrDeploymentUnavailable = errors.New("revision requires approval or another deployment is unresolved")
var ErrDeploymentState = errors.New("deployment is no longer in the expected state")

type Deployment struct {
	ID                 int64     `json:"id"`
	RevisionID         int64     `json:"revision_id"`
	PreviousRevisionID *int64    `json:"previous_revision_id,omitempty"`
	ValidationID       int64     `json:"validation_id"`
	Operation          string    `json:"operation"`
	Status             string    `json:"status"`
	RestartAuthorized  bool      `json:"restart_authorized"`
	RequestedAt        time.Time `json:"requested_at"`
	FinishedAt         *time.Time `json:"finished_at,omitempty"`
}

func (s Store) GetDeployment(ctx context.Context, id int64) (Deployment, error) {
	var deployment Deployment
	err := s.Pool.QueryRow(ctx, `
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status,
			restart_authorized, requested_at, finished_at
		FROM luminor.configuration_deployments WHERE id = $1`, id).
		Scan(&deployment.ID, &deployment.RevisionID, &deployment.PreviousRevisionID,
			&deployment.ValidationID, &deployment.Operation, &deployment.Status, &deployment.RestartAuthorized,
			&deployment.RequestedAt, &deployment.FinishedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrNotFound
	}
	return deployment, err
}

// ClaimDeployment reserves the pending request. An interrupted worker leaves it
// in applying so that another worker cannot repeat an unknown engine change.
func (s Store) ClaimDeployment(ctx context.Context) (Deployment, error) {
	var deployment Deployment
	err := s.Pool.QueryRow(ctx, `
		WITH claimed AS (
			UPDATE luminor.configuration_deployments SET status = 'applying'
			WHERE status = 'pending'
			RETURNING id, revision_id, previous_revision_id, validation_id, operation,
				status, restart_authorized, requested_at, actor_id
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT actor_id, 'config.' || operation || '.applying', revision_id FROM claimed
		)
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		FROM claimed`).Scan(&deployment.ID, &deployment.RevisionID, &deployment.PreviousRevisionID,
		&deployment.ValidationID, &deployment.Operation, &deployment.Status, &deployment.RestartAuthorized,
		&deployment.RequestedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrNotFound
	}
	return deployment, err
}

func (s Store) CompleteDeployment(ctx context.Context, id int64, result string) error {
	if result != "applied" && result != "failed" && result != "recovery_required" {
		return ErrDeploymentState
	}
	row, err := s.Pool.Exec(ctx, `
		WITH completed AS (
			UPDATE luminor.configuration_deployments SET status = $2,
				finished_at = CASE WHEN $2 = 'recovery_required' THEN NULL ELSE CURRENT_TIMESTAMP END
			WHERE id = $1 AND status = 'applying'
			RETURNING actor_id, revision_id, operation, status
		)
		INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
		SELECT actor_id, 'config.' || operation || '.' || status, revision_id FROM completed`, id, result)
	if err == nil && row.RowsAffected() != 1 {
		return ErrDeploymentState
	}
	return err
}

func (s Store) DeploymentApprovalCurrent(ctx context.Context, deployment Deployment) (bool, error) {
	var approved bool
	err := s.Pool.QueryRow(ctx, `
		SELECT COALESCE((SELECT id = $2 AND result = 'approved'
			FROM luminor.configuration_validations WHERE revision_id = $1 ORDER BY id DESC LIMIT 1), false)`,
		deployment.RevisionID, deployment.ValidationID).Scan(&approved)
	return approved, err
}

func (s Store) RecordDeploymentRecovery(ctx context.Context, id int64) error {
	row, err := s.Pool.Exec(ctx, `
		WITH recovered AS (
			UPDATE luminor.configuration_deployments
			SET status = 'failed', finished_at = CURRENT_TIMESTAMP
			WHERE id = $1 AND status IN ('applying', 'recovery_required')
			RETURNING revision_id, operation
		)
		INSERT INTO luminor.audit_events (event_type, configuration_revision_id)
		SELECT 'config.' || operation || '.restored_locally', revision_id FROM recovered`, id)
	if err == nil && row.RowsAffected() != 1 {
		return ErrDeploymentState
	}
	return err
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
