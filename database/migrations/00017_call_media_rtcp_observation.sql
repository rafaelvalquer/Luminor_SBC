-- +goose Up
CREATE TABLE luminor.call_media_rtcp_observation (
    node text NOT NULL,
    boot text NOT NULL,
    logical_call text NOT NULL,
    attempt bigint NOT NULL,
    leg text NOT NULL CHECK (leg IN ('ingress', 'egress')),
    capture_id bigint NOT NULL CHECK (capture_id BETWEEN 1 AND 4294967295),
    observed_us bigint NOT NULL CHECK (observed_us BETWEEN 1 AND 253402300799999999),
    reporter_ssrc bigint NOT NULL CHECK (reporter_ssrc BETWEEN 0 AND 4294967295),
    packet_type smallint NOT NULL CHECK (packet_type IN (200, 201)),
    facts jsonb NOT NULL CHECK (jsonb_typeof(facts) = 'object'),
    PRIMARY KEY (node, boot, logical_call, attempt, leg, capture_id, observed_us, reporter_ssrc, packet_type),
    CONSTRAINT call_media_rtcp_observation_attempt_fk
        FOREIGN KEY (node, boot, logical_call, attempt)
        REFERENCES luminor.call_media_attempt (node, boot, logical_call, attempt) ON DELETE CASCADE
);

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_cdr_writer') THEN
        GRANT SELECT, INSERT ON luminor.call_media_rtcp_observation TO luminor_cdr_writer;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
DROP TABLE luminor.call_media_rtcp_observation;
