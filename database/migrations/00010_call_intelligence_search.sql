-- +goose Up
SET LOCAL lock_timeout = '2s';

-- Nullable and without a default, so this does not rewrite existing CDRs.
ALTER TABLE luminor.cdr_milestone ADD COLUMN search_started_us bigint;

-- +goose StatementBegin
CREATE FUNCTION luminor.preserve_cdr_search_start() RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.search_started_us := NEW.observed_us;
    ELSE
        -- On the first correction of a historical CDR, retain its prior start.
        NEW.search_started_us := COALESCE(OLD.search_started_us, OLD.observed_us);
    END IF;
    RETURN NEW;
END
$$;
-- +goose StatementEnd

CREATE TRIGGER cdr_milestone_preserve_search_start
    BEFORE INSERT OR UPDATE OF observed_us, search_started_us ON luminor.cdr_milestone
    FOR EACH ROW WHEN (NEW.leg = '' AND NEW.attempt = 0 AND NEW.phase = 'cdr.started')
    EXECUTE FUNCTION luminor.preserve_cdr_search_start();

-- +goose Down
SET LOCAL lock_timeout = '2s';
DROP TRIGGER cdr_milestone_preserve_search_start ON luminor.cdr_milestone;
DROP FUNCTION luminor.preserve_cdr_search_start();
ALTER TABLE luminor.cdr_milestone DROP COLUMN search_started_us;
