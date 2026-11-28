-- +goose Up
ALTER TABLE luminor.audit_events
    ADD COLUMN target_user_id bigint REFERENCES luminor.users(id) ON DELETE SET NULL;

-- +goose Down
ALTER TABLE luminor.audit_events DROP COLUMN target_user_id;
