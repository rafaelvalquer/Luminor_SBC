-- +goose Up
-- +goose StatementBegin
DO $$
DECLARE
    audit_table constant regclass := 'luminor.audit_events'::regclass;
    capture_column record;
BEGIN
    -- No. 17 had a different meaning on the former integration branch.
    -- Require the Core RTCP schema before claiming a canonical version 23.
    IF NOT EXISTS (
        SELECT FROM pg_constraint
        WHERE conrelid = to_regclass('luminor.call_media_rtcp_observation')
          AND conname = 'call_media_rtcp_observation_attempt_fk'
          AND confrelid = to_regclass('luminor.call_media_attempt')
          AND contype = 'f' AND convalidated
    ) THEN
        RAISE EXCEPTION 'Packet Capture requires reconciled Core RTCP migration 17';
    END IF;

    LOCK TABLE luminor.audit_events IN ACCESS EXCLUSIVE MODE;
    SELECT attnum, atttypid, attnotnull, atthasdef, attidentity, attgenerated
      INTO capture_column
      FROM pg_attribute
     WHERE attrelid = audit_table AND attname = 'packet_capture_id'
       AND attnum > 0 AND NOT attisdropped;

    IF FOUND THEN
        IF capture_column.atttypid <> 'text'::regtype OR capture_column.attnotnull
           OR capture_column.atthasdef OR capture_column.attidentity <> ''
           OR capture_column.attgenerated <> ''
           OR NOT EXISTS (
               SELECT FROM pg_constraint
               WHERE conrelid = audit_table
                 AND conname = 'audit_events_packet_capture_id_check'
                 AND contype = 'c' AND convalidated
                 AND conkey = ARRAY[capture_column.attnum]
                 AND pg_get_expr(conbin, conrelid) = '(packet_capture_id ~ ''^[a-f0-9]{32}$''::text)'
           )
        THEN
            RAISE EXCEPTION 'Packet Capture audit column is incompatible with the legacy schema';
        END IF;

        -- Existing grants and revocations are operator policy. Preserve them.
        RETURN;
    END IF;

    IF EXISTS (SELECT FROM luminor.role_permissions WHERE permission LIKE 'packetcapture:%') THEN
        RAISE EXCEPTION 'Packet Capture grants exist without the audit column';
    END IF;

    ALTER TABLE luminor.audit_events ADD COLUMN packet_capture_id text
        CONSTRAINT audit_events_packet_capture_id_check
        CHECK (packet_capture_id ~ '^[a-f0-9]{32}$');

    INSERT INTO luminor.role_permissions (role_name, permission) VALUES
        ('admin', 'packetcapture:read'),
        ('admin', 'packetcapture:start'),
        ('admin', 'packetcapture:stop'),
        ('admin', 'packetcapture:download'),
        ('admin', 'packetcapture:delete');
END
$$;
-- +goose StatementEnd

-- +goose Down
-- The audit column and grants may predate this migration. Their provenance
-- cannot be inferred from the canonical ledger after reconciliation.
-- +goose StatementBegin
DO $$
BEGIN
    RAISE EXCEPTION 'Packet Capture schema downgrade requires a pre-upgrade backup';
END
$$;
-- +goose StatementEnd
