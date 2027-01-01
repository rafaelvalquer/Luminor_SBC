package configuration

import (
	"context"
	"errors"
	"time"
)

// WithRegistrantWrite serializes registration updates with configuration
// publication and audits the applied revision without storing credentials.
func (s Store) WithRegistrantWrite(ctx context.Context, actor int64, action func() error) error {
	if s.Pool == nil {
		return ErrDeploymentUnavailable
	}
	tx, err := s.beginDeploymentChange(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	var revision int64
	var busy bool
	err = tx.QueryRow(ctx, `
		SELECT coalesce((SELECT revision_id FROM luminor.configuration_deployments
		  WHERE status = 'applied' ORDER BY id DESC LIMIT 1), 0),
		  EXISTS (SELECT FROM luminor.configuration_deployments
		    WHERE status IN ('pending','applying','recovery_required'))
	`).Scan(&revision, &busy)
	if err != nil {
		return err
	}
	if revision == 0 || busy {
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
