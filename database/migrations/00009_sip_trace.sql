-- +goose Up
CREATE TABLE luminor.sip_trace (
    id text PRIMARY KEY CHECK (id ~ '^[a-f0-9]{64}$'),
    node text NOT NULL CHECK (node ~ '^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$'),
    boot text NOT NULL CHECK (boot ~ '^[a-f0-9]{32}$'),
    first_us bigint NOT NULL CHECK (first_us > 0),
    last_us bigint NOT NULL CHECK (last_us >= first_us),
    partial boolean NOT NULL DEFAULT false
);

CREATE INDEX sip_trace_expiration ON luminor.sip_trace (last_us, id);
CREATE INDEX sip_trace_listing ON luminor.sip_trace (first_us DESC, id DESC);

CREATE TABLE luminor.sip_trace_expired (
    id text PRIMARY KEY CHECK (id ~ '^[a-f0-9]{64}$'),
    expired_us bigint NOT NULL CHECK (expired_us > 0)
);

CREATE INDEX sip_trace_expired_cleanup ON luminor.sip_trace_expired (expired_us, id);

CREATE TABLE luminor.sip_trace_message (
    trace_id text NOT NULL REFERENCES luminor.sip_trace (id) ON DELETE CASCADE,
    id bigint GENERATED ALWAYS AS IDENTITY,
    observed_us bigint NOT NULL CHECK (observed_us > 0),
    leg text NOT NULL CHECK (leg IN ('ingress', 'egress', 'unknown')),
    direction text NOT NULL CHECK (direction IN ('in', 'out', 'unknown')),
    attempt integer CHECK (attempt IS NULL OR (attempt > 0 AND leg = 'egress')),
    method text NOT NULL CHECK (method IN ('INVITE', 'ACK', 'BYE', 'CANCEL', 'OPTIONS', 'REGISTER', 'PRACK', 'SUBSCRIBE', 'NOTIFY', 'PUBLISH', 'INFO', 'REFER', 'MESSAGE', 'UPDATE', 'OTHER')),
    cseq bigint NOT NULL CHECK (cseq BETWEEN 0 AND 2147483647),
    status smallint CHECK (status BETWEEN 100 AND 699),
    transaction_key bytea NOT NULL CHECK (octet_length(transaction_key) = 32),
    dialog_key bytea CHECK (octet_length(dialog_key) = 32),
    PRIMARY KEY (trace_id, id)
);

CREATE INDEX sip_trace_message_order ON luminor.sip_trace_message (trace_id, observed_us, id);
CREATE INDEX sip_trace_message_transaction ON luminor.sip_trace_message (trace_id, transaction_key);
CREATE INDEX sip_trace_message_dialog ON luminor.sip_trace_message (trace_id, dialog_key);

INSERT INTO luminor.role_permissions (role_name, permission) VALUES
    ('admin', 'siptrace:read'),
    ('operator', 'siptrace:read');

-- Em produção, provisionar a credencial do coletor separadamente da API.
-- GRANT USAGE ON SCHEMA luminor TO luminor_sip_trace_writer;
-- GRANT SELECT, INSERT, UPDATE (first_us, last_us, partial), DELETE ON luminor.sip_trace TO luminor_sip_trace_writer;
-- GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO luminor_sip_trace_writer;
-- GRANT SELECT, INSERT ON luminor.sip_trace_message TO luminor_sip_trace_writer;
-- GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
-- Para a credencial de leitura, limitar o acesso aos metadados expostos pela API.
-- GRANT USAGE ON SCHEMA luminor TO luminor_sip_trace_reader;
-- GRANT SELECT ON luminor.sip_trace, luminor.sip_trace_expired, luminor.cdr_milestone TO luminor_sip_trace_reader;
-- GRANT SELECT (trace_id, id, observed_us, leg, direction, attempt, method, cseq, status)
--     ON luminor.sip_trace_message TO luminor_sip_trace_reader;

-- +goose Down
DELETE FROM luminor.role_permissions WHERE permission = 'siptrace:read';
DROP TABLE luminor.sip_trace_message;
DROP TABLE luminor.sip_trace_expired;
DROP TABLE luminor.sip_trace;
