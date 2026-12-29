-- +goose Up
ALTER TABLE luminor.configuration_deployments
    DROP CONSTRAINT configuration_deployments_operation_check,
    ADD CONSTRAINT configuration_deployments_operation_check
        CHECK (operation IN ('publish', 'rollback', 'rc1_publish', 'rc1_rollback')),
    ADD CONSTRAINT configuration_rc1_restart_authorization
        CHECK (operation NOT IN ('rc1_publish', 'rc1_rollback') OR restart_authorized);

-- The isolated provisioning process registers only locally verified generations.
CREATE TABLE luminor.configuration_rc1_generations (
    generation_sha256 text PRIMARY KEY CHECK (generation_sha256 ~ '^[0-9a-f]{64}$'),
    revision_id bigint NOT NULL REFERENCES luminor.configuration_revisions(id),
    validation_id bigint NOT NULL REFERENCES luminor.configuration_validations(id),
    base_opensips_sha256 text NOT NULL CHECK (base_opensips_sha256 ~ '^[0-9a-f]{64}$'),
    sealed_opensips_sha256 text NOT NULL CHECK (sealed_opensips_sha256 ~ '^[0-9a-f]{64}$')
);

CREATE TABLE luminor.configuration_rc1_baselines (
    deployment_id bigint PRIMARY KEY REFERENCES luminor.configuration_deployments(id),
    generation_sha256 text NOT NULL REFERENCES luminor.configuration_rc1_generations(generation_sha256)
);

CREATE TABLE luminor.configuration_rc1_deployments (
    deployment_id bigint PRIMARY KEY REFERENCES luminor.configuration_deployments(id),
    expected_active_deployment_id bigint NOT NULL REFERENCES luminor.configuration_deployments(id),
    previous_generation_sha256 text NOT NULL REFERENCES luminor.configuration_rc1_generations(generation_sha256),
    target_generation_sha256 text NOT NULL REFERENCES luminor.configuration_rc1_generations(generation_sha256),
    CHECK (deployment_id > expected_active_deployment_id),
    CHECK (previous_generation_sha256 <> target_generation_sha256)
);

-- +goose Down
-- Refuse a downgrade if there is RC.1 deployment history to preserve.
ALTER TABLE luminor.configuration_deployments
    DROP CONSTRAINT configuration_rc1_restart_authorization,
    DROP CONSTRAINT configuration_deployments_operation_check,
    ADD CONSTRAINT configuration_deployments_operation_check CHECK (operation IN ('publish', 'rollback'));
DROP TABLE luminor.configuration_rc1_deployments;
DROP TABLE luminor.configuration_rc1_baselines;
DROP TABLE luminor.configuration_rc1_generations;
