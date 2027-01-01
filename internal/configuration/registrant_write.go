package configuration

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// WithRegistrantWrite serializes registration updates with configuration
// publication and audits the applied revision without storing credentials.
func (s Store) WithRegistrantWrite(ctx context.Context, actor, expectedDeployment int64, action func() error) error {
	if s.Pool == nil {
		return ErrDeploymentUnavailable
	}
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var deployment, revision int64
	var busy bool
	err = tx.QueryRow(ctx, `
		SELECT active.id, active.revision_id,
		  EXISTS (SELECT FROM luminor.configuration_deployments
		    WHERE status IN ('pending','applying','recovery_required'))
		FROM (SELECT id, revision_id FROM luminor.configuration_deployments
		      WHERE status = 'applied' ORDER BY id DESC LIMIT 1) AS active
	`).Scan(&deployment, &revision, &busy)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrDeploymentUnavailable
	}
	if err != nil {
		return err
	}
	if busy || (expectedDeployment != 0 && deployment != expectedDeployment) {
		return ErrDeploymentUnavailable
	}
	if _, err = tx.Exec(ctx, `
		INSERT INTO luminor.audit_events (actor_id, event_type, configuration_revision_id)
		VALUES ($1, 'config.registrant.write_requested', $2)
	`, actor, revision); err != nil {
		return err
	}
	actionErr := action()
	// Preserve the request audit when delivery or the broker's reply is uncertain.
	finish, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Second)
	defer cancel()
	return errors.Join(actionErr, tx.Commit(finish))
}
