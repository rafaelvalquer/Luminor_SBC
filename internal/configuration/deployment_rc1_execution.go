package configuration

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

// RC1Execution binds the claimed request to the two independently verified artifacts.
type RC1Execution struct {
	RC1Deployment
	PreviousSealedSHA256 string
	TargetSealedSHA256   string
}

// GetRC1Execution checks the claim and the active application in one database
// snapshot. Restoration and receipt reconciliation use the original approvals.
func (s Store) GetRC1Execution(ctx context.Context, id int64, requireCurrentApproval bool) (RC1Execution, error) {
	var execution RC1Execution
	if id <= 0 {
		return execution, ErrDeploymentUnavailable
	}
	err := s.Pool.QueryRow(ctx, `
		WITH active AS (
			SELECT id, revision_id, validation_id, operation FROM luminor.configuration_deployments
			WHERE status = 'applied' ORDER BY id DESC LIMIT 1
		)
		SELECT d.id, d.revision_id, d.previous_revision_id, d.validation_id,
			d.operation, d.status, d.restart_authorized, d.requested_at, d.finished_at,
			b.expected_active_deployment_id, b.previous_generation_sha256, b.target_generation_sha256,
			previous.sealed_opensips_sha256, target.sealed_opensips_sha256
		FROM luminor.configuration_deployments d
		JOIN luminor.configuration_rc1_deployments b ON b.deployment_id = d.id
		JOIN active a ON a.id = b.expected_active_deployment_id AND a.revision_id = d.previous_revision_id
		LEFT JOIN luminor.configuration_rc1_baselines baseline ON baseline.deployment_id = a.id
		LEFT JOIN luminor.configuration_rc1_deployments applied ON applied.deployment_id = a.id
		JOIN luminor.configuration_rc1_generations previous ON previous.generation_sha256 = b.previous_generation_sha256
			AND previous.revision_id = a.revision_id
			AND previous.generation_sha256 = CASE
				WHEN a.operation IN ('publish', 'rollback') THEN baseline.generation_sha256
				WHEN a.operation IN ('rc1_publish', 'rc1_rollback') THEN applied.target_generation_sha256
			END
		JOIN luminor.configuration_rc1_generations target ON target.generation_sha256 = b.target_generation_sha256
			AND target.revision_id = d.revision_id
		JOIN luminor.configuration_revisions previous_revision ON previous_revision.id = previous.revision_id
			AND previous_revision.opensips_sha256 = previous.base_opensips_sha256
		JOIN luminor.configuration_revisions target_revision ON target_revision.id = target.revision_id
			AND target_revision.opensips_sha256 = target.base_opensips_sha256
		JOIN luminor.configuration_validations previous_approval ON previous_approval.id = a.validation_id
			AND previous_approval.revision_id = a.revision_id AND previous_approval.result = 'approved'
		JOIN luminor.configuration_validations target_approval ON target_approval.id = d.validation_id
			AND target_approval.revision_id = d.revision_id AND target_approval.result = 'approved'
		WHERE d.id = $1 AND d.operation IN ('rc1_publish', 'rc1_rollback')
			AND d.status IN ('applying', 'recovery_required') AND d.restart_authorized
			AND previous_revision.opensips_sha256 = encode(sha256(convert_to(previous_revision.opensips_config, 'UTF8')), 'hex')
			AND previous_revision.profile_sha256 = encode(sha256(previous_revision.profile), 'hex')
			AND target_revision.opensips_sha256 = encode(sha256(convert_to(target_revision.opensips_config, 'UTF8')), 'hex')
			AND target_revision.profile_sha256 = encode(sha256(target_revision.profile), 'hex')
			AND (NOT $2 OR (
				d.status = 'applying' AND d.actor_id > 0 AND target.validation_id = d.validation_id
				AND NOT EXISTS (
					SELECT 1 FROM luminor.configuration_validations later
					WHERE later.revision_id = d.revision_id AND later.id > d.validation_id
				)
				AND EXISTS (
					SELECT 1 FROM luminor.users actor
					JOIN luminor.role_permissions permission ON permission.role_name = actor.role_name
					WHERE actor.id = d.actor_id AND actor.enabled AND permission.permission = 'config:deploy'
				)
			))`, id, requireCurrentApproval).Scan(
		&execution.ID, &execution.RevisionID, &execution.PreviousRevisionID, &execution.ValidationID,
		&execution.Operation, &execution.Status, &execution.RestartAuthorized, &execution.RequestedAt, &execution.FinishedAt,
		&execution.ExpectedActiveID, &execution.PreviousGeneration, &execution.TargetGeneration,
		&execution.PreviousSealedSHA256, &execution.TargetSealedSHA256,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return execution, ErrDeploymentUnavailable
	}
	return execution, err
}
