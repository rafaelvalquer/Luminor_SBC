-- +goose Up
ALTER TABLE luminor.sip_trace
    ADD COLUMN capture_gap boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT sip_trace_capture_gap_is_partial CHECK (NOT capture_gap OR partial);

-- +goose StatementBegin
CREATE FUNCTION luminor.preserve_sip_trace_capture_gap() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.capture_gap := OLD.capture_gap OR NEW.capture_gap;
    NEW.partial := NEW.partial OR NEW.capture_gap;
    RETURN NEW;
END
$$;
-- +goose StatementEnd

CREATE TRIGGER sip_trace_preserve_capture_gap
BEFORE UPDATE OF capture_gap, partial ON luminor.sip_trace
FOR EACH ROW EXECUTE FUNCTION luminor.preserve_sip_trace_capture_gap();

-- +goose StatementBegin
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_sip_trace_writer') THEN
        GRANT UPDATE (capture_gap) ON luminor.sip_trace TO luminor_sip_trace_writer;
    END IF;
END
$$;
-- +goose StatementEnd

-- +goose Down
DROP TRIGGER sip_trace_preserve_capture_gap ON luminor.sip_trace;
DROP FUNCTION luminor.preserve_sip_trace_capture_gap();
ALTER TABLE luminor.sip_trace DROP COLUMN capture_gap;
