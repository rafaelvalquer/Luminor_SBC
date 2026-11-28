-- +goose Up
CREATE TABLE luminor.configuration_validations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id bigint NOT NULL REFERENCES luminor.configuration_revisions(id),
    actor_id bigint REFERENCES luminor.users(id) ON DELETE SET NULL,
    result text NOT NULL CHECK (result IN ('approved', 'rejected', 'artifact_changed', 'unavailable')),
    checked_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX configuration_validations_revision_idx
    ON luminor.configuration_validations (revision_id, id DESC);

-- +goose Down
DROP TABLE luminor.configuration_validations;
