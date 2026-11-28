-- +goose Up
CREATE TABLE luminor.user_totp (
    user_id bigint PRIMARY KEY REFERENCES luminor.users(id) ON DELETE CASCADE,
    sealed_secret bytea NOT NULL CHECK (octet_length(sealed_secret) = 48),
    setup_expires_at timestamptz NOT NULL,
    enabled_at timestamptz,
    failed_attempts integer NOT NULL DEFAULT 0 CHECK (failed_attempts BETWEEN 0 AND 5),
    last_step bigint CHECK (last_step >= 0),
    CHECK ((enabled_at IS NULL) = (last_step IS NULL))
);

-- +goose Down
DROP TABLE luminor.user_totp;
