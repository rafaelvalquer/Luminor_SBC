-- +goose Up
ALTER TABLE luminor.sip_trace_message
    DROP CONSTRAINT sip_trace_message_diagnostic_pair,
    ADD CONSTRAINT sip_trace_message_tls_diagnostic_pair CHECK (
        (diagnostic_transport IS NULL AND diagnostic_sip_bytes IS NULL)
        OR (
            diagnostic_transport IS NOT NULL
            AND diagnostic_sip_bytes IS NOT NULL
            AND diagnostic_transport IN ('udp', 'tcp', 'tls')
            AND diagnostic_sip_bytes BETWEEN 1 AND 32768
        )
    );

-- +goose Down
-- Keep existing TLS observations. PostgreSQL rejects this down migration while
-- TLS observations remain, so the entire migration is rolled back.
ALTER TABLE luminor.sip_trace_message
    DROP CONSTRAINT sip_trace_message_tls_diagnostic_pair,
    ADD CONSTRAINT sip_trace_message_diagnostic_pair CHECK (
        (diagnostic_transport IS NULL AND diagnostic_sip_bytes IS NULL)
        OR (
            diagnostic_transport IS NOT NULL
            AND diagnostic_sip_bytes IS NOT NULL
            AND diagnostic_transport IN ('udp', 'tcp')
            AND diagnostic_sip_bytes BETWEEN 1 AND 32768
        )
    );
