-- +goose Up
CREATE SCHEMA luminor;
REVOKE ALL ON SCHEMA luminor FROM PUBLIC;

CREATE TABLE luminor.roles (
    name text PRIMARY KEY CHECK (name IN ('admin', 'operator', 'viewer'))
);

CREATE TABLE luminor.role_permissions (
    role_name text NOT NULL REFERENCES luminor.roles(name),
    permission text NOT NULL CHECK (permission <> ''),
    PRIMARY KEY (role_name, permission)
);

INSERT INTO luminor.roles (name) VALUES ('admin'), ('operator'), ('viewer');
INSERT INTO luminor.role_permissions (role_name, permission) VALUES
    ('admin', 'system:read'),
    ('admin', 'media:read'),
    ('admin', 'users:manage'),
    ('operator', 'system:read'),
    ('operator', 'media:read'),
    ('viewer', 'system:read');

CREATE TABLE luminor.users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL UNIQUE CHECK (username ~ '^[a-z][a-z0-9_.-]{2,63}$'),
    password_hash text NOT NULL CHECK (password_hash LIKE '$argon2id$%'),
    role_name text NOT NULL REFERENCES luminor.roles(name),
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    password_changed_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE luminor.sessions (
    token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    user_id bigint NOT NULL REFERENCES luminor.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    CHECK (expires_at > created_at),
    CHECK (revoked_at IS NULL OR revoked_at >= created_at)
);

CREATE INDEX sessions_user_idx ON luminor.sessions(user_id);
CREATE INDEX sessions_expiry_idx ON luminor.sessions(expires_at);

CREATE TABLE luminor.audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor_id bigint REFERENCES luminor.users(id) ON DELETE SET NULL,
    event_type text NOT NULL CHECK (event_type <> '')
);

-- +goose Down
DROP TABLE luminor.audit_events;
DROP TABLE luminor.sessions;
DROP TABLE luminor.users;
DROP TABLE luminor.role_permissions;
DROP TABLE luminor.roles;
DROP SCHEMA luminor;
