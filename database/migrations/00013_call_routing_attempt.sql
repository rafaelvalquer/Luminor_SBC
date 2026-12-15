-- +goose Up
CREATE TABLE luminor.call_routing_attempt (
    node text NOT NULL,
    boot text NOT NULL,
    logical_call text NOT NULL,
    attempt bigint NOT NULL CHECK (attempt BETWEEN 1 AND 4294967295),
    observed_us bigint NOT NULL CHECK (observed_us > 0),
    facts jsonb NOT NULL,
    PRIMARY KEY (node, boot, logical_call, attempt)
);

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_cdr_writer') THEN
        GRANT SELECT, INSERT ON luminor.call_routing_attempt TO luminor_cdr_writer;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
        GRANT SELECT ON luminor.call_routing_attempt TO luminor_alpha_api;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
DROP TABLE luminor.call_routing_attempt;
