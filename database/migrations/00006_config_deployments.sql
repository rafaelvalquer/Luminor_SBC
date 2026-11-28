-- +goose Up
INSERT INTO luminor.role_permissions (role_name, permission) VALUES ('admin', 'config:deploy');

CREATE TABLE luminor.configuration_deployments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id bigint NOT NULL REFERENCES luminor.configuration_revisions(id),
    previous_revision_id bigint REFERENCES luminor.configuration_revisions(id),
    actor_id bigint REFERENCES luminor.users(id) ON DELETE SET NULL,
    validation_id bigint NOT NULL REFERENCES luminor.configuration_validations(id),
    operation text NOT NULL CHECK (operation IN ('publish', 'rollback')),
    status text NOT NULL DEFAULT 'pending' CHECK (status IN (
        'pending', 'applying', 'applied', 'failed', 'recovery_required'
    )),
    restart_authorized boolean NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at timestamptz,
    CHECK ((finished_at IS NOT NULL) = (status IN ('applied', 'failed')))
);

CREATE UNIQUE INDEX configuration_one_unresolved_deployment
    ON luminor.configuration_deployments ((1))
    WHERE status IN ('pending', 'applying', 'recovery_required');

-- +goose Down
DROP TABLE luminor.configuration_deployments;
DELETE FROM luminor.role_permissions WHERE permission = 'config:deploy';
