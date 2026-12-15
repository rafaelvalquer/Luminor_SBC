-- +goose Up
CREATE TABLE luminor.routing_admission (
    node text NOT NULL,
    boot text NOT NULL CHECK (boot ~ '^[0-9a-f]{32}$'),
    transaction_digest text NOT NULL CHECK (transaction_digest ~ '^[0-9a-f]{64}$'),
    observed_us bigint NOT NULL CHECK (observed_us BETWEEN 1 AND 253402300799999999),
    facts jsonb NOT NULL CHECK (jsonb_typeof(facts) = 'object'),
    PRIMARY KEY (node, boot, transaction_digest)
);
CREATE INDEX routing_admission_recent ON luminor.routing_admission
    (observed_us DESC, node, boot, transaction_digest);
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_cdr_writer') THEN
        GRANT SELECT, INSERT ON luminor.routing_admission TO luminor_cdr_writer;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
        GRANT SELECT ON luminor.routing_admission TO luminor_alpha_api;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
DROP TABLE luminor.routing_admission;
