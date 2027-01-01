#!/usr/bin/env bash
# Reconcile the two published meanings of schema 17 before applying later migrations.
set -euo pipefail
umask 077

goose=$1
migrations=$2
dsn=$3

psql() { command psql -X -q --set=ON_ERROR_STOP=1 --dbname="$dsn" "$@"; }

schema_origin() {
    psql -At <<'SQL'
SELECT to_regclass('public.goose_db_version') IS NOT NULL AS has_ledger \gset
\if :has_ledger
WITH applied AS (
    SELECT version_id
    FROM (
        SELECT DISTINCT ON (version_id) version_id, is_applied
        FROM public.goose_db_version
        ORDER BY version_id, id DESC
    ) AS history
    WHERE is_applied
), footprint AS (
    SELECT
        to_regclass('luminor.call_media_attempt') AS attempt,
        to_regclass('luminor.call_media_rtcp_observation') AS rtcp,
        EXISTS (
            SELECT FROM pg_attribute a
            WHERE a.attrelid = to_regclass('luminor.audit_events')
                AND a.attname = 'packet_capture_id' AND NOT a.attisdropped
        ) AS pcap_column,
        COALESCE((SELECT max(version_id) FROM applied), 0) AS latest,
        EXISTS (SELECT FROM applied WHERE version_id = 16) AS applied16
), signatures AS (
    SELECT *,
        EXISTS (
            SELECT FROM pg_constraint fk
            JOIN pg_class rel ON rel.oid = fk.conrelid AND rel.relkind = 'r'
            WHERE fk.conrelid = rtcp AND fk.confrelid = attempt
                AND fk.conname = 'call_media_rtcp_observation_attempt_fk'
                AND fk.contype = 'f' AND fk.convalidated AND fk.confdeltype = 'c'
                AND EXISTS (SELECT FROM pg_constraint pk WHERE pk.conrelid = rtcp AND pk.contype = 'p')
        ) AS core17,
        EXISTS (
            SELECT FROM pg_attribute a
            JOIN pg_constraint c ON c.conrelid = a.attrelid AND c.conkey = ARRAY[a.attnum]
            WHERE a.attrelid = to_regclass('luminor.audit_events')
                AND a.attname = 'packet_capture_id' AND NOT a.attisdropped
                AND a.atttypid = 'text'::regtype AND NOT a.attnotnull AND NOT a.atthasdef
                AND a.attidentity = '' AND a.attgenerated = ''
                AND c.conname = 'audit_events_packet_capture_id_check'
                AND c.contype = 'c' AND c.convalidated
                AND pg_get_expr(c.conbin, c.conrelid) = '(packet_capture_id ~ ''^[a-f0-9]{32}$''::text)'
        ) AS pcap17
    FROM footprint
)
SELECT CASE
    WHEN latest > 25 OR (pcap_column AND NOT pcap17)
        OR ((attempt IS NOT NULL) <> applied16)
        OR EXISTS (
            SELECT FROM generate_series(1, latest) AS expected(version_id)
            WHERE NOT EXISTS (SELECT FROM applied WHERE applied.version_id = expected.version_id)
                AND NOT (expected.version_id = 16 AND latest = 17 AND pcap17 AND rtcp IS NULL)
        ) THEN 'invalid'
    WHEN latest <= 16 AND rtcp IS NULL AND NOT pcap_column THEN 'ready'
    WHEN latest = 17 AND pcap17 AND rtcp IS NULL THEN
        CASE WHEN applied16 THEN 'legacy' ELSE 'legacy-before-16' END
    WHEN latest >= 17 AND core17 AND (latest < 23 OR pcap17) THEN 'ready'
    ELSE 'invalid'
END FROM signatures;
\else
SELECT CASE WHEN to_regnamespace('luminor') IS NULL THEN 'ready' ELSE 'invalid' END;
\endif
SQL
}

origin=$(schema_origin)
if [[ $origin == legacy-before-16 ]]; then
    "$goose" -dir "$migrations" -allow-missing postgres "$dsn" up-to 17
    origin=$(schema_origin)
fi

if [[ $origin == legacy ]]; then
    # Version 17 is already in Goose's ledger. Apply the exact Core Up SQL in
    # one transaction. A retry recognizes the RTCP table if that commit won.
    repair=$(mktemp -d)
    trap 'rm -f -- "$repair/00017_call_media_rtcp_observation.sql"; rmdir -- "$repair"' EXIT
    cp -- "$migrations/00017_call_media_rtcp_observation.sql" "$repair/"
    "$goose" -no-versioning -dir "$repair" postgres "$dsn" up
    origin=$(schema_origin)
fi

if [[ $origin != ready ]]; then
    echo 'O histórico de migrações ou o esquema PostgreSQL não corresponde a uma origem suportada.' >&2
    exit 69
fi
"$goose" -dir "$migrations" postgres "$dsn" up
