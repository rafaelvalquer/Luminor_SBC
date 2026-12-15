-- +goose Up
ALTER TABLE luminor.sip_trace_message
    ADD COLUMN diagnostic_transport text,
    ADD COLUMN diagnostic_sip_bytes integer,
    ADD CONSTRAINT sip_trace_message_diagnostic_pair CHECK (
        (diagnostic_transport IS NULL AND diagnostic_sip_bytes IS NULL)
        OR (
            diagnostic_transport IS NOT NULL
            AND diagnostic_sip_bytes IS NOT NULL
            AND diagnostic_transport IN ('udp', 'tcp')
            AND diagnostic_sip_bytes BETWEEN 1 AND 32768
        )
    );

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
        GRANT SELECT (diagnostic_transport, diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_alpha_api;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_sip_trace_reader') THEN
        GRANT SELECT (diagnostic_transport, diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_sip_trace_reader;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
ALTER TABLE luminor.sip_trace_message
    DROP CONSTRAINT sip_trace_message_diagnostic_pair,
    DROP COLUMN diagnostic_transport,
    DROP COLUMN diagnostic_sip_bytes;
