-- +goose Up
CREATE TABLE luminor.call_media_rtcp_window_conflict (
    node text NOT NULL,
    boot text NOT NULL,
    logical_call text NOT NULL,
    attempt bigint NOT NULL CHECK (attempt BETWEEN 1 AND 4294967295),
    serial bigint NOT NULL CHECK (serial BETWEEN 1 AND 4294967295),
    record text NOT NULL CHECK (octet_length(record) <= 766 AND starts_with(record, 'w2|')),
    PRIMARY KEY (node, boot, logical_call, attempt, serial, record)
);

CREATE INDEX call_media_rtcp_window_session_idx
    ON luminor.call_media_rtcp_window (node, split_part(record, '|', 6), boot, logical_call, attempt);

CREATE INDEX call_media_rtcp_window_conflict_session_idx
    ON luminor.call_media_rtcp_window_conflict (node, split_part(record, '|', 6), boot, logical_call, attempt);

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_cdr_writer') THEN
        GRANT SELECT, INSERT ON luminor.call_media_rtcp_window_conflict TO luminor_cdr_writer;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
DROP TABLE luminor.call_media_rtcp_window_conflict;
DROP INDEX luminor.call_media_rtcp_window_session_idx;
