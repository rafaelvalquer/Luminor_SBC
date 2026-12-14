-- +goose Up
CREATE TABLE luminor.cdr_event (
    id text PRIMARY KEY,
    payload bytea NOT NULL
);

CREATE TABLE luminor.commercial_session (
    node text NOT NULL,
    boot text NOT NULL,
    logical_call text NOT NULL,
    PRIMARY KEY (node, boot, logical_call)
);

CREATE TABLE luminor.cdr_milestone (
    node text NOT NULL,
    boot text NOT NULL,
    logical_call text NOT NULL,
    leg text NOT NULL,
    attempt bigint NOT NULL,
    phase text NOT NULL,
    observed_us bigint NOT NULL,
    sip_response smallint,
    producer_sequence numeric(20, 0) NOT NULL,
    PRIMARY KEY (node, boot, logical_call, leg, attempt, phase),
    FOREIGN KEY (node, boot, logical_call)
        REFERENCES luminor.commercial_session (node, boot, logical_call)
);

-- Provision the dedicated PostgreSQL role outside the database migration.
-- Minimum grants for a role named luminor_cdr_writer:
-- GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer;
-- GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session TO luminor_cdr_writer;
-- GRANT SELECT, INSERT ON luminor.cdr_milestone TO luminor_cdr_writer;
-- GRANT UPDATE (observed_us, sip_response, producer_sequence)
--     ON luminor.cdr_milestone TO luminor_cdr_writer;

-- +goose Down
DROP TABLE luminor.cdr_milestone;
DROP TABLE luminor.commercial_session;
DROP TABLE luminor.cdr_event;
