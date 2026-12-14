-- +goose NO TRANSACTION

-- +goose Up
-- Online builds keep the CDR writer available during an upgrade.
CREATE INDEX CONCURRENTLY IF NOT EXISTS cdr_milestone_call_search_time
    ON luminor.cdr_milestone ((COALESCE(search_started_us, observed_us)) DESC, node DESC, boot DESC, logical_call DESC)
    WHERE leg = '' AND attempt = 0 AND phase = 'cdr.started';

CREATE INDEX CONCURRENTLY IF NOT EXISTS cdr_milestone_call_search_node
    ON luminor.cdr_milestone (node, (COALESCE(search_started_us, observed_us)) DESC, boot DESC, logical_call DESC)
    WHERE leg = '' AND attempt = 0 AND phase = 'cdr.started';

-- A canceled online build may leave an invalid index.
-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_index
        WHERE indexrelid IN ('luminor.cdr_milestone_call_search_time'::regclass,
                             'luminor.cdr_milestone_call_search_node'::regclass)
          AND NOT indisvalid
    ) THEN
        RAISE EXCEPTION 'invalid Call Intelligence search index; drop the invalid index concurrently before retrying';
    END IF;
END $$;
-- +goose StatementEnd

-- +goose Down
DROP INDEX CONCURRENTLY IF EXISTS luminor.cdr_milestone_call_search_node;
DROP INDEX CONCURRENTLY IF EXISTS luminor.cdr_milestone_call_search_time;
