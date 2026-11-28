-- +goose Up
INSERT INTO luminor.role_permissions (role_name, permission) VALUES
    ('admin', 'config:read'), ('admin', 'config:write'), ('operator', 'config:read');

CREATE TABLE luminor.configuration_revisions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_by bigint REFERENCES luminor.users(id) ON DELETE SET NULL,
    description text NOT NULL CHECK (char_length(description) BETWEEN 1 AND 200),
    profile bytea NOT NULL CHECK (octet_length(profile) BETWEEN 2 AND 131072),
    profile_sha256 text NOT NULL CHECK (profile_sha256 ~ '^[0-9a-f]{64}$'),
    opensips_config text NOT NULL CHECK (octet_length(opensips_config) BETWEEN 1 AND 524288),
    opensips_sha256 text NOT NULL CHECK (opensips_sha256 ~ '^[0-9a-f]{64}$')
);

ALTER TABLE luminor.audit_events ADD COLUMN configuration_revision_id bigint
    REFERENCES luminor.configuration_revisions(id) ON DELETE SET NULL;

-- +goose Down
ALTER TABLE luminor.audit_events DROP COLUMN configuration_revision_id;
DROP TABLE luminor.configuration_revisions;
DELETE FROM luminor.role_permissions WHERE permission IN ('config:read', 'config:write');
