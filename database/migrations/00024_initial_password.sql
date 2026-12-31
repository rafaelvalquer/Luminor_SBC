-- +goose Up
ALTER TABLE luminor.users
    ADD COLUMN password_change_required boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT initial_password_admin_only
        CHECK (NOT password_change_required OR (username = 'admin' AND role_name = 'admin'));

-- +goose StatementBegin
CREATE FUNCTION luminor.complete_initial_password(
    old_token_hash bytea, new_password_hash text, new_token_hash bytea
) RETURNS TABLE (username text, role_name text, expires_at timestamptz)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    admin_id bigint;
    changed_at timestamptz;
BEGIN
    IF octet_length(old_token_hash) IS DISTINCT FROM 32
        OR octet_length(new_token_hash) IS DISTINCT FROM 32
        OR new_password_hash IS NULL OR new_password_hash NOT LIKE '$argon2id$%' THEN
        RETURN;
    END IF;

    SELECT u.id INTO admin_id
    FROM luminor.users u WHERE u.enabled AND u.password_change_required AND u.username = 'admin';
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM pg_advisory_xact_lock(-admin_id);

    -- Serialize a concurrent logout or password change with this request.
    PERFORM 1 FROM luminor.sessions s JOIN luminor.users u ON u.id = s.user_id
    WHERE u.id = admin_id AND u.enabled AND u.password_change_required
        AND s.token_hash = old_token_hash AND s.revoked_at IS NULL
        AND s.expires_at > clock_timestamp() AND s.created_at >= u.password_changed_at
    FOR UPDATE OF s, u;
    IF NOT FOUND THEN
        RETURN;
    END IF;

    UPDATE luminor.sessions s SET revoked_at = greatest(s.created_at, clock_timestamp())
    WHERE s.user_id = admin_id AND s.revoked_at IS NULL;
    changed_at := clock_timestamp();
    UPDATE luminor.users u SET password_hash = new_password_hash,
        password_changed_at = changed_at, password_change_required = false
    WHERE u.id = admin_id;
    INSERT INTO luminor.audit_events (actor_id, event_type) VALUES (admin_id, 'admin.first_password_changed');
    INSERT INTO luminor.sessions (token_hash, user_id, created_at, expires_at)
    VALUES (new_token_hash, admin_id, changed_at, changed_at + interval '8 hours');
    RETURN QUERY SELECT u.username, u.role_name, changed_at + interval '8 hours'
    FROM luminor.users u WHERE u.id = admin_id;
END;
$$;
-- +goose StatementEnd
REVOKE ALL ON FUNCTION luminor.complete_initial_password(bytea, text, bytea) FROM PUBLIC;

-- +goose Down
DROP FUNCTION luminor.complete_initial_password(bytea, text, bytea);
ALTER TABLE luminor.users DROP COLUMN password_change_required;
