-- +goose Up
SET LOCAL lock_timeout = '2s';

-- Columns are nullable for existing CDRs and producers that did not observe a number.
ALTER TABLE luminor.cdr_milestone
    ADD COLUMN origin_number text,
    ADD COLUMN destination_number text,
    ADD CONSTRAINT cdr_milestone_received_numbers CHECK (
        (origin_number IS NULL AND destination_number IS NULL) OR (
            leg = '' AND attempt = 0 AND phase = 'cdr.started'
            AND (origin_number IS NULL OR origin_number COLLATE "C" ~ '^[+]?[0-9]{1,20}$')
            AND (destination_number IS NULL OR destination_number COLLATE "C" ~ '^[+]?[0-9]{1,20}$')
        )
    );

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_cdr_writer') THEN
        GRANT UPDATE (origin_number, destination_number) ON luminor.cdr_milestone TO luminor_cdr_writer;
    END IF;
END
$$;
-- +goose StatementEnd

CREATE INDEX cdr_milestone_search_origin
    ON luminor.cdr_milestone (origin_number, (COALESCE(search_started_us, observed_us)) DESC, node DESC, boot DESC, logical_call DESC)
    WHERE leg = '' AND attempt = 0 AND phase = 'cdr.started' AND origin_number IS NOT NULL;

CREATE INDEX cdr_milestone_search_destination
    ON luminor.cdr_milestone (destination_number, (COALESCE(search_started_us, observed_us)) DESC, node DESC, boot DESC, logical_call DESC)
    WHERE leg = '' AND attempt = 0 AND phase = 'cdr.started' AND destination_number IS NOT NULL;

-- +goose Down
SET LOCAL lock_timeout = '2s';
DROP INDEX luminor.cdr_milestone_search_destination;
DROP INDEX luminor.cdr_milestone_search_origin;
ALTER TABLE luminor.cdr_milestone
    DROP CONSTRAINT cdr_milestone_received_numbers,
    DROP COLUMN destination_number,
    DROP COLUMN origin_number;
