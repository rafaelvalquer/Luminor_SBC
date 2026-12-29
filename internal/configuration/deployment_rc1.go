package configuration

import (
	"context"
	"errors"
	"regexp"

	"github.com/jackc/pgx/v5"
)

var rc1GenerationPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

type RC1Request struct {
	TargetGeneration  string `json:"target_generation"`
	ExpectedActiveID  int64  `json:"expected_active_deployment_id"`
	RestartAuthorized bool   `json:"restart_authorized"`
}

type RC1Deployment struct {
	Deployment
	ExpectedActiveID   int64  `json:"expected_active_deployment_id"`
	PreviousGeneration string `json:"previous_generation"`
	TargetGeneration   string `json:"target_generation"`
}

// RequestRC1Deployment reserves the same unresolved slot as ordinary deployments.
// The locally provisioned registry binds each generation to one exact validation.
func (s Store) RequestRC1Deployment(ctx context.Context, actor int64, operation string, input RC1Request) (RC1Deployment, error) {
	var deployment RC1Deployment
	if actor <= 0 || !input.RestartAuthorized || input.ExpectedActiveID <= 0 ||
		!rc1GenerationPattern.MatchString(input.TargetGeneration) ||
		(operation != "publish" && operation != "rollback") {
		return deployment, ErrDeploymentUnavailable
	}
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return deployment, err
	}
	defer tx.Rollback(ctx)

	var activeID, activeRevision int64
	var previousGeneration string
	err = tx.QueryRow(ctx, `
		WITH active AS (
			SELECT id, revision_id, validation_id, operation FROM luminor.configuration_deployments
			WHERE status = 'applied' ORDER BY id DESC LIMIT 1
		)
		SELECT active.id, active.revision_id, COALESCE(generation.generation_sha256, '')
		FROM active
		JOIN luminor.configuration_revisions revision ON revision.id = active.revision_id
		JOIN luminor.configuration_validations approved ON approved.id = active.validation_id
			AND approved.revision_id = active.revision_id AND approved.result = 'approved'
		LEFT JOIN luminor.configuration_rc1_baselines baseline ON baseline.deployment_id = active.id
		LEFT JOIN luminor.configuration_rc1_deployments rc1 ON rc1.deployment_id = active.id
		LEFT JOIN luminor.configuration_rc1_generations generation ON generation.generation_sha256 = CASE
			WHEN active.operation IN ('publish', 'rollback') THEN baseline.generation_sha256
			WHEN active.operation IN ('rc1_publish', 'rc1_rollback') THEN rc1.target_generation_sha256
		END AND generation.revision_id = active.revision_id
			AND generation.base_opensips_sha256 = revision.opensips_sha256
			AND revision.opensips_sha256 = encode(sha256(convert_to(revision.opensips_config, 'UTF8')), 'hex')`).
		Scan(&activeID, &activeRevision, &previousGeneration)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrActiveDeploymentChanged
	}
	if err != nil {
		return deployment, err
	}
	if input.ExpectedActiveID != activeID {
		return deployment, ErrActiveDeploymentChanged
	}
	if previousGeneration == "" || previousGeneration == input.TargetGeneration {
		return deployment, ErrDeploymentUnavailable
	}

	err = tx.QueryRow(ctx, `
		WITH target AS (
			SELECT g.revision_id, g.validation_id
			FROM luminor.configuration_rc1_generations g
			JOIN luminor.configuration_revisions r ON r.id = g.revision_id
			JOIN LATERAL (
				SELECT id, result FROM luminor.configuration_validations
				WHERE revision_id = g.revision_id ORDER BY id DESC LIMIT 1
			) latest ON latest.id = g.validation_id AND latest.result = 'approved'
			WHERE g.generation_sha256 = $1
				AND g.base_opensips_sha256 = r.opensips_sha256
				AND r.opensips_sha256 = encode(sha256(convert_to(r.opensips_config, 'UTF8')), 'hex')
				AND r.profile_sha256 = encode(sha256(r.profile), 'hex')
				AND ($3 = 'rc1_publish' OR EXISTS (
					SELECT 1 FROM luminor.configuration_deployments d
					JOIN luminor.configuration_validations approved ON approved.id = d.validation_id
						AND approved.revision_id = d.revision_id AND approved.result = 'approved'
					LEFT JOIN luminor.configuration_rc1_baselines b ON b.deployment_id = d.id
					LEFT JOIN luminor.configuration_rc1_deployments c ON c.deployment_id = d.id
					WHERE d.status = 'applied' AND d.revision_id = g.revision_id
						AND $1 = CASE
							WHEN d.operation IN ('publish', 'rollback') THEN b.generation_sha256
							WHEN d.operation IN ('rc1_publish', 'rc1_rollback') THEN c.target_generation_sha256
						END
				))
		), requested AS (
			INSERT INTO luminor.configuration_deployments
				(revision_id, previous_revision_id, actor_id, validation_id, operation, restart_authorized)
			SELECT revision_id, $4, $2, validation_id, $3, true FROM target
			ON CONFLICT DO NOTHING
			RETURNING id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized, requested_at
		), attached AS (
			INSERT INTO luminor.configuration_rc1_deployments
				(deployment_id, expected_active_deployment_id, previous_generation_sha256, target_generation_sha256)
			SELECT id, $5, $6, $1 FROM requested
			RETURNING deployment_id, expected_active_deployment_id, previous_generation_sha256, target_generation_sha256
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT $2, 'config.' || operation || '.requested', revision_id FROM requested
		)
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized,
			requested_at, expected_active_deployment_id, previous_generation_sha256, target_generation_sha256
		FROM requested JOIN attached ON deployment_id = id`,
		input.TargetGeneration, actor, "rc1_"+operation, activeRevision, activeID, previousGeneration).
		Scan(&deployment.ID, &deployment.RevisionID, &deployment.PreviousRevisionID, &deployment.ValidationID,
			&deployment.Operation, &deployment.Status, &deployment.RestartAuthorized, &deployment.RequestedAt,
			&deployment.ExpectedActiveID, &deployment.PreviousGeneration, &deployment.TargetGeneration)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrDeploymentUnavailable
	}
	if err != nil {
		return deployment, err
	}
	return deployment, tx.Commit(ctx)
}

// ClaimRC1Deployment reserves a laboratory request for the dedicated executor.
// As with the ordinary executor, approval must be rechecked before runtime effects.
func (s Store) ClaimRC1Deployment(ctx context.Context) (RC1Deployment, error) {
	var deployment RC1Deployment
	err := s.Pool.QueryRow(ctx, `
		WITH claimed AS (
			UPDATE luminor.configuration_deployments AS d SET status = 'applying'
			FROM luminor.configuration_rc1_deployments AS rc1
			WHERE d.id = rc1.deployment_id AND d.status = 'pending'
				AND d.operation IN ('rc1_publish', 'rc1_rollback')
			RETURNING d.id, d.revision_id, d.previous_revision_id, d.validation_id, d.operation, d.status,
				d.restart_authorized, d.requested_at, d.actor_id, rc1.expected_active_deployment_id,
				rc1.previous_generation_sha256, rc1.target_generation_sha256
		), audited AS (
			INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
			SELECT actor_id, 'config.' || operation || '.applying', revision_id FROM claimed
		)
		SELECT id, revision_id, previous_revision_id, validation_id, operation, status, restart_authorized,
			requested_at, expected_active_deployment_id, previous_generation_sha256, target_generation_sha256
		FROM claimed`).Scan(&deployment.ID, &deployment.RevisionID, &deployment.PreviousRevisionID, &deployment.ValidationID,
		&deployment.Operation, &deployment.Status, &deployment.RestartAuthorized, &deployment.RequestedAt,
		&deployment.ExpectedActiveID, &deployment.PreviousGeneration, &deployment.TargetGeneration)
	if errors.Is(err, pgx.ErrNoRows) {
		return deployment, ErrNotFound
	}
	return deployment, err
}

// CompleteRC1Deployment is reserved for the RC.1 executor after checking its local receipt.
func (s Store) CompleteRC1Deployment(ctx context.Context, id int64, result string) error {
	if result != "applied" && result != "failed" && result != "recovery_required" {
		return ErrDeploymentState
	}
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	count, err := tx.Exec(ctx, `
		WITH completed AS (
			UPDATE luminor.configuration_deployments d SET status = $2,
				finished_at = CASE WHEN $2 = 'recovery_required' THEN NULL ELSE CURRENT_TIMESTAMP END
			FROM luminor.configuration_rc1_deployments rc1
			WHERE d.id = $1 AND rc1.deployment_id = d.id
				AND (d.status = 'applying' OR (d.status = 'recovery_required' AND $2 IN ('applied', 'failed')))
				AND d.operation IN ('rc1_publish', 'rc1_rollback')
				AND ($2 = 'recovery_required' OR rc1.expected_active_deployment_id = (
					SELECT id FROM luminor.configuration_deployments
					WHERE status = 'applied' ORDER BY id DESC LIMIT 1
				))
			RETURNING d.actor_id, d.revision_id, d.operation, d.status
		)
		INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
		SELECT actor_id, 'config.' || operation || '.' || status, revision_id FROM completed`, id, result)
	if err != nil {
		return err
	}
	if count.RowsAffected() != 1 {
		return ErrDeploymentState
	}
	return tx.Commit(ctx)
}
