package configuration

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

var ErrDeploymentUnavailable = errors.New("revision requires approval or another deployment is unresolved")
var ErrDeploymentState = errors.New("deployment is no longer in the expected state")
var ErrActiveDeploymentChanged = errors.New("active deployment changed since review")
var ErrRC2MediaDraft = errors.New("RC.2 media drafts cannot be deployed")
var ErrRC1MediaDraft = errors.New("RC.1 laboratory media drafts cannot be deployed")

func CheckDeployableArtifact(artifact string) error {
	for line := range strings.SplitSeq(artifact, "\n") {
		if strings.TrimSpace(line) == "# luminor-requires: rc1-g729-lab-v1" {
			return ErrRC1MediaDraft
		}
		if line == "# luminor-requires: rc2-media-draft-v1" {
			return ErrRC2MediaDraft
		}
	}
	return nil
}

type Deployment struct {
	ID                 int64      `json:"id"`
	RevisionID         int64      `json:"revision_id"`
	PreviousRevisionID *int64     `json:"previous_revision_id,omitempty"`
	ValidationID       int64      `json:"validation_id"`
	Operation          string     `json:"operation"`
	Status             string     `json:"status"`
	RestartAuthorized  bool       `json:"restart_authorized"`
	RequestedAt        time.Time  `json:"requested_at"`
	FinishedAt         *time.Time `json:"finished_at,omitempty"`
}

type DeploymentState struct {
	Active *Deployment `json:"active"`
	Latest *Deployment `json:"latest"`
}

func (s Store) GetDeploymentState(ctx context.Context) (DeploymentState, error) {
	var state DeploymentState
	err := s.Pool.QueryRow(ctx, `
		WITH deployments AS NOT MATERIALIZED (
			SELECT id, revision_id, previous_revision_id, validation_id, operation, status,
				restart_authorized, requested_at, finished_at
			FROM luminor.configuration_deployments
		)
		SELECT
			(SELECT row_to_json(active) FROM
				(SELECT * FROM deployments WHERE status = 'applied' ORDER BY id DESC LIMIT 1) active),
			(SELECT row_to_json(latest) FROM
				(SELECT * FROM deployments ORDER BY id DESC LIMIT 1) latest)`).Scan(&state.Active, &state.Latest)
	return state, err
}

func (s Store) beginDeploymentChange(ctx context.Context) (pgx.Tx, error) {
	tx, err := s.Pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return nil, err
	}
	// Take the lock before reading active state or releasing the unresolved slot.
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(1279872329, 4)`); err != nil {
		_ = tx.Rollback(ctx)
		return nil, err
	}
	return tx, nil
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
			WHERE status = 'pending' AND operation IN ('publish', 'rollback')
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
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	row, err := tx.Exec(ctx, `
		WITH completed AS (
			UPDATE luminor.configuration_deployments SET status = $2,
				finished_at = CASE WHEN $2 = 'recovery_required' THEN NULL ELSE CURRENT_TIMESTAMP END
			WHERE id = $1 AND status = 'applying' AND operation IN ('publish', 'rollback')
			RETURNING actor_id, revision_id, operation, status
		)
		INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
		SELECT actor_id, 'config.' || operation || '.' || status, revision_id FROM completed`, id, result)
	if err != nil {
		return err
	}
	if row.RowsAffected() != 1 {
		return ErrDeploymentState
	}
	return tx.Commit(ctx)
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
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	row, err := tx.Exec(ctx, `
		WITH recovered AS (
			UPDATE luminor.configuration_deployments
			SET status = 'failed', finished_at = CURRENT_TIMESTAMP
			WHERE id = $1 AND status IN ('applying', 'recovery_required')
				AND operation IN ('publish', 'rollback')
			RETURNING revision_id, operation
		)
		INSERT INTO luminor.audit_events (event_type, configuration_revision_id)
		SELECT 'config.' || operation || '.restored_locally', revision_id FROM recovered`, id)
	if err != nil {
		return err
	}
	if row.RowsAffected() != 1 {
		return ErrDeploymentState
	}
	return tx.Commit(ctx)
}

func (s Store) RequestDeployment(ctx context.Context, revision, actor int64, operation string, restart bool, expectedActiveID *int64) (Deployment, error) {
	var deployment Deployment
	if operation != "publish" && operation != "rollback" {
		return deployment, ErrDeploymentUnavailable
	}
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return deployment, err
	}
	defer tx.Rollback(ctx)
	var activeID int64
	var activeRevision *int64
	var activeOperation string
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(active.id, 0), active.revision_id, COALESCE(active.operation, '')
		FROM (SELECT 1) baseline
		LEFT JOIN LATERAL (
			SELECT id, revision_id, operation FROM luminor.configuration_deployments
			WHERE status = 'applied' ORDER BY id DESC LIMIT 1
		) active ON true`).Scan(&activeID, &activeRevision, &activeOperation); err != nil {
		return deployment, err
	}
	if expectedActiveID != nil && *expectedActiveID != activeID {
		return deployment, ErrActiveDeploymentChanged
	}
	var artifact string
	if err := tx.QueryRow(ctx, `SELECT opensips_config FROM luminor.configuration_revisions WHERE id = $1`, revision).
		Scan(&artifact); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return deployment, ErrDeploymentUnavailable
		}
		return deployment, err
	}
	if err := CheckDeployableArtifact(artifact); err != nil {
		return deployment, err
	}
	if activeOperation != "" && activeOperation != "publish" && activeOperation != "rollback" {
		return deployment, ErrDeploymentUnavailable
	}
	err = tx.QueryRow(ctx, `
		WITH latest_validation AS (
			SELECT id, result FROM luminor.configuration_validations
			WHERE revision_id = $1 ORDER BY id DESC LIMIT 1
		), requested AS (
			INSERT INTO luminor.configuration_deployments
				(revision_id, previous_revision_id, actor_id, validation_id, operation, restart_authorized)
			SELECT $1, $5, $2, id, $3, $4 FROM latest_validation
			WHERE result = 'approved' AND ($3 = 'publish' OR EXISTS (
				SELECT 1 FROM luminor.configuration_deployments
				WHERE revision_id = $1 AND status = 'applied' AND operation IN ('publish', 'rollback')
			))
			ON CONFLICT DO NOTHING
			RETURNING id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT $2, 'config.' || operation || '.requested', revision_id FROM requested
		)
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		FROM requested`, revision, actor, operation, restart, activeRevision).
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
