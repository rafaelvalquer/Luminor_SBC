-- +goose Up
CREATE INDEX call_media_rtcp_history_order
    ON luminor.call_media_rtcp_observation
    (node, boot, logical_call, attempt, observed_us, leg, capture_id, reporter_ssrc, packet_type);

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
        GRANT SELECT ON luminor.call_media_rtcp_observation TO luminor_alpha_api;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
        REVOKE SELECT ON luminor.call_media_rtcp_observation FROM luminor_alpha_api;
    END IF;
END
$$;
-- +goose StatementEnd
DROP INDEX luminor.call_media_rtcp_history_order;
