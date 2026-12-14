-- +goose Up
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_sip_trace_writer') THEN
        GRANT UPDATE (leg, attempt) ON luminor.sip_trace_message TO luminor_sip_trace_writer;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_sip_trace_writer') THEN
        REVOKE UPDATE (leg, attempt) ON luminor.sip_trace_message FROM luminor_sip_trace_writer;
    END IF;
END
$$;
-- +goose StatementEnd
