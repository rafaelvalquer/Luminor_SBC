#!/usr/bin/env bash
# Verify the PostgreSQL transaction used by the unified Debian restore.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/lib/postgresql/17/bin:$PATH

[[ $EUID == 0 && -f /.dockerenv ]]
[[ $(find /sys/class/net -mindepth 1 -maxdepth 1 -printf '%f\n') == lo ]]
goose=${1:?path to the built goose binary}
[[ $goose == /* && -x $goose ]]
socket=/var/run/postgresql
[[ -d $socket && -z $(find "$socket" -mindepth 1 -maxdepth 1 -print -quit) ]]
source "$(dirname -- "${BASH_SOURCE[0]}")/restore-unified-clean-debian.sh"

root=$(mktemp -d)
install -d -m 0700 -o postgres -g postgres "$root/cluster"
chmod 0711 "$root"
trap '
    runuser -u postgres -- pg_ctl -D "$root/cluster" -m fast -w stop >/dev/null 2>&1 || :
    rm -rf -- "$root"
' EXIT

runuser -u postgres -- initdb -D "$root/cluster" --no-locale --auth-local=peer --auth-host=reject >"$root/init.log"
runuser -u postgres -- pg_ctl -D "$root/cluster" -l "$root/cluster/server.log" -w start \
    -o "-c cluster_name=luminor_restore_proof -c listen_addresses= -k $socket"
runuser -u postgres -- createdb --host="$socket" luminor_alpha
[[ $(pg -c "SELECT current_setting('cluster_name'),current_setting('listen_addresses'),current_setting('fsync')") == 'luminor_restore_proof||on' ]]
runuser -u postgres -- "$goose" -dir "$(dirname -- "${BASH_SOURCE[0]}")/../database/migrations" \
    postgres "host=$socket port=5432 dbname=luminor_alpha user=postgres sslmode=disable" up-to 22
pg <<'SQL'
REVOKE CONNECT, TEMP ON DATABASE luminor_alpha FROM PUBLIC;
INSERT INTO luminor.commercial_session VALUES ('fixture', repeat('a',32), repeat('b',64));
INSERT INTO luminor.cdr_milestone
    (node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
    VALUES ('fixture',repeat('a',32),repeat('b',64),'ingress',0,'started',1,1);
INSERT INTO luminor.sip_trace (id,node,boot,first_us,last_us)
    VALUES (repeat('b',64),'fixture',repeat('a',32),1,1);
INSERT INTO luminor.sip_trace_message
    (trace_id,observed_us,leg,direction,method,cseq,transaction_key)
    VALUES (repeat('b',64),1,'ingress','in','INVITE',1,decode(repeat('ab',32),'hex'));
INSERT INTO luminor.call_routing_attempt
    VALUES ('fixture',repeat('a',32),repeat('b',64),1,1,'{"source":"restored"}');
SQL
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/backup.dump"
prepare_postgres_restore "$root/backup.dump" "$root/restore.sql"
head -c 64 "$root/backup.dump" >"$root/incomplete.dump"
if prepare_postgres_restore "$root/incomplete.dump" "$root/incomplete.sql" >"$root/incomplete.log" 2>&1; then
    echo 'accepted an incomplete archive' >&2
    exit 1
fi

# Leave a different state in the destination. Rejected restores must keep
# its rows and per-database access settings, even after executing dump DDL.
pg <<'SQL'
TRUNCATE luminor.commercial_session, luminor.sip_trace, luminor.call_routing_attempt CASCADE;
INSERT INTO luminor.commercial_session VALUES ('fixture', repeat('a',32), repeat('c',64));
INSERT INTO luminor.cdr_milestone
    (node,boot,logical_call,leg,attempt,phase,observed_us,producer_sequence)
    VALUES ('fixture',repeat('a',32),repeat('c',64),'ingress',0,'started',2,1);
SQL
catalog_sql="SELECT oid,datacl FROM pg_database WHERE datname='luminor_alpha'"
catalog=$(pg -c "$catalog_sql")
row_sql='SELECT left(logical_call,1) FROM luminor.commercial_session'
route_sql="SELECT facts->>'source' FROM luminor.call_routing_attempt"
version_sql='SELECT max(version_id) FROM public.goose_db_version WHERE is_applied'
version=$(pg -c "$version_sql")
expect_original() {
    [[ $(pg -c "$catalog_sql") == "$catalog" ]]
    [[ $(pg -c "$counts_sql") == '1|1|0' ]]
    [[ $(pg -c "$row_sql") == c ]]
    [[ -z $(pg -c "$route_sql") ]]
    [[ $(pg -c "$version_sql") == "$version" ]]
}
expect_original

if restore_postgres "$root/restore.sql" '1|1|2' >"$root/counts.log" 2>&1; then
    echo 'committed a restore with mismatched counts' >&2
    exit 1
fi
grep -Fq 'restored PostgreSQL counts differ from the backup' "$root/counts.log"
expect_original

cp "$root/restore.sql" "$root/failing.sql"
printf "\nSELECT 1 / 0;\n" >>"$root/failing.sql"
if restore_postgres "$root/failing.sql" '1|1|1' >"$root/sql.log" 2>&1; then
    echo 'committed a restore with a late SQL error' >&2
    exit 1
fi
grep -Fq 'division by zero' "$root/sql.log"
expect_original

restore_postgres "$root/restore.sql" '1|1|1'
[[ $(pg -c "$catalog_sql") == "$catalog" ]]
[[ $(pg -c "$counts_sql") == '1|1|1' ]]
[[ $(pg -c "$row_sql") == b ]]
[[ $(pg -c "$route_sql") == restored ]]
[[ $(pg -c "$version_sql") == "$version" ]]
# A Standard v1 snapshot still verifies the fourth, routing-attempt count.
restore_postgres "$root/restore.sql" '1|1|1|1'
[[ $(pg -c "$route_sql") == restored ]]

pg <<'SQL'
INSERT INTO luminor.call_media_attempt VALUES ('fixture',repeat('a',32),repeat('b',64),1,1,'{}');
INSERT INTO luminor.call_media_rtcp_window VALUES ('fixture',repeat('a',32),repeat('b',64),1,1,'w2|fixture');
INSERT INTO luminor.call_media_rtcp_window_conflict
    VALUES ('fixture',repeat('a',32),repeat('b',64),1,1,'w2|conflict');
INSERT INTO luminor.call_media_rtcp_observation
    VALUES ('fixture',repeat('a',32),repeat('b',64),1,'ingress',1,1,1,200,'{}');
CREATE TYPE luminor.restore_acl_probe AS ENUM ('fixture');
CREATE PROCEDURE luminor.restore_acl_probe_proc(value luminor.restore_acl_probe)
    LANGUAGE SQL AS 'SELECT value';
SQL
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/w2.dump"
prepare_postgres_restore "$root/w2.dump" "$root/w2.sql"
for role in luminor_cdr_writer luminor_alpha_api luminor_sip_trace_writer; do
    getent passwd "$role" >/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin "$role"
done
pg <<'SQL'
CREATE ROLE luminor_cdr_writer LOGIN;
CREATE ROLE luminor_alpha_api LOGIN;
CREATE ROLE luminor_sip_trace_writer LOGIN;
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_cdr_writer, luminor_alpha_api, luminor_sip_trace_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer, luminor_alpha_api, luminor_sip_trace_writer;
GRANT SELECT, INSERT ON luminor.call_media_rtcp_window, luminor.call_media_rtcp_window_conflict,
    luminor.call_media_rtcp_observation TO luminor_cdr_writer;
GRANT SELECT (diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_alpha_api;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
REVOKE EXECUTE ON FUNCTION luminor.preserve_cdr_search_start() FROM PUBLIC;
REVOKE EXECUTE ON PROCEDURE luminor.restore_acl_probe_proc(luminor.restore_acl_probe) FROM PUBLIC;
REVOKE USAGE ON TYPE luminor.restore_acl_probe FROM PUBLIC;
GRANT EXECUTE ON PROCEDURE luminor.restore_acl_probe_proc(luminor.restore_acl_probe) TO luminor_cdr_writer;
GRANT USAGE ON TYPE luminor.restore_acl_probe TO luminor_cdr_writer;
TRUNCATE luminor.call_media_rtcp_window, luminor.call_media_rtcp_window_conflict, luminor.call_media_rtcp_observation;
SQL
token=12345678-1234-1234-1234-123456789abc
for wrong in '1|1|1|1|2|1|1' '1|1|1|1|1|2|1' '1|1|1|1|1|1|2'; do
    if restore_postgres "$root/w2.sql" "$wrong" "$token" >"$root/w2-counts.log" 2>&1; then
        echo 'committed a W2 restore with mismatched counts' >&2
        exit 1
    fi
    grep -Fq 'restored PostgreSQL counts differ from the backup' "$root/w2-counts.log"
    [[ $(pg -c "SELECT (SELECT count(*) FROM luminor.call_media_rtcp_window),
        (SELECT count(*) FROM luminor.call_media_rtcp_window_conflict),
        (SELECT count(*) FROM luminor.call_media_rtcp_observation),
        to_regclass('luminor_lab_recovery.observability_commit') IS NULL") == '0|0|0|t' ]]
done
restore_postgres "$root/w2.sql" '1|1|1|1|1|1|1' "$token" >"$root/w2-restore.log"
grep -Eq '^LUMINOR_RESTORE_XID=[0-9]+$' "$root/w2-restore.log"
[[ $(pg -c 'SELECT token FROM luminor_lab_recovery.observability_commit') == "$token" ]]
as_role() {
    local role=$1
    shift
    runuser -u "$role" -- psql -XAtq --no-password -v ON_ERROR_STOP=1 -h "$socket" -U "$role" -d luminor_alpha "$@"
}
[[ $(as_role luminor_cdr_writer -c 'SELECT count(*) FROM luminor.call_media_rtcp_window') == 1 ]]
[[ $(as_role luminor_alpha_api -c 'SELECT count(diagnostic_sip_bytes) FROM luminor.sip_trace_message') == 0 ]]
if as_role luminor_alpha_api -c 'SELECT transaction_key FROM luminor.sip_trace_message' >"$root/column.log" 2>&1; then
    echo 'restore widened restricted SIP trace grants' >&2
    exit 1
fi
grep -Fq 'permission denied' "$root/column.log"
[[ $(as_role luminor_sip_trace_writer -c "SELECT nextval('luminor.sip_trace_message_id_seq')") =~ ^[0-9]+$ ]]
[[ $(as_role luminor_alpha_api -c "SELECT has_function_privilege('luminor.preserve_cdr_search_start()', 'EXECUTE'),
    has_function_privilege('luminor.restore_acl_probe_proc(luminor.restore_acl_probe)', 'EXECUTE'),
    has_type_privilege('luminor.restore_acl_probe', 'USAGE')") == 'f|f|f' ]]
as_role luminor_cdr_writer -c "CALL luminor.restore_acl_probe_proc('fixture'::luminor.restore_acl_probe)"
[[ $(as_role luminor_cdr_writer -c "SELECT has_type_privilege('luminor.restore_acl_probe', 'USAGE')") == t ]]
printf 'P8 POSTGRESQL W2 COUNTS, WITNESS, ROLLBACK AND DESTINATION GRANTS PASS\n'

# Exercise the v20-to-v21 bridge using the exact Goose migration from the source
# tree. The CRLF copy also covers artifacts produced from a Windows checkout.
migration_dir=$(realpath "$(dirname -- "${BASH_SOURCE[0]}")/../database/migrations")
migration=$root/00021_sip_trace_capture_gap.sql
awk '{sub(/\r$/, ""); printf "%s\r\n", $0}' "$migration_dir/00021_sip_trace_capture_gap.sql" >"$migration"
dsn="host=$socket port=5432 dbname=luminor_alpha user=postgres sslmode=disable"
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" down-to 20
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/pre-gap.dump"
prepare_postgres_restore "$root/pre-gap.dump" "$root/pre-gap.sql"
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" up-to 21
pg -c 'GRANT SELECT, UPDATE (partial) ON luminor.sip_trace TO luminor_sip_trace_writer'
restore_postgres "$root/pre-gap.sql" '1|1|1|1|1|1|1' '' "$migration"
gap_sql='SELECT partial, capture_gap, first_us, last_us FROM luminor.sip_trace'
[[ $(pg -c "$gap_sql") == 'f|f|1|1' && $(pg -c "$version_sql") == 21 ]]
[[ $(as_role luminor_sip_trace_writer -c "SELECT
    has_column_privilege('luminor.sip_trace', 'capture_gap', 'UPDATE'),
    has_column_privilege('luminor.sip_trace', 'node', 'UPDATE')") == 't|f' ]]
as_role luminor_sip_trace_writer -c 'UPDATE luminor.sip_trace SET capture_gap = true'
as_role luminor_sip_trace_writer -c 'UPDATE luminor.sip_trace SET partial = false'
[[ $(pg -c "$gap_sql") == 't|t|1|1' ]]

runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/gap.dump"
prepare_postgres_restore "$root/gap.dump" "$root/gap.sql"
pg -c 'DELETE FROM luminor.sip_trace'
restore_postgres "$root/gap.sql" '1|1|1|1|1|1|1' '' "$migration"
[[ $(pg -c "$gap_sql") == 't|t|1|1' && $(pg -c "$version_sql") == 21 ]]

pg -c 'INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (26, true)'
if restore_postgres "$root/pre-gap.sql" '1|1|1|1|1|1|1' '' "$migration" >"$root/gap-future.log" 2>&1; then
    echo 'accepted the v20 bridge on a newer destination' >&2
    exit 1
fi
grep -Fq 'destination PostgreSQL schema is newer than this restore' "$root/gap-future.log"
[[ $(pg -c "$gap_sql") == 't|t|1|1' && $(pg -c "$version_sql") == 25 ]]
pg -c 'DELETE FROM public.goose_db_version WHERE version_id = 25'
printf 'P8 POSTGRESQL SIP CAPTURE GAP RESTORE, MIGRATION AND ROLLBACK PASS\n'

migration_tls=$migration_dir/00022_sip_trace_tls_diagnostic.sql
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" up-to 22
tls_sql="SELECT diagnostic_transport FROM luminor.sip_trace_message WHERE diagnostic_transport IS NOT NULL"
pg -c "UPDATE luminor.sip_trace_message SET diagnostic_transport = 'tls', diagnostic_sip_bytes = 432"
cat >"$root/failed-tls.sql" <<'SQL'
-- +goose Up
SELECT CAST('fixture migration failure' AS integer);
-- +goose Down
SELECT 1;
SQL
for bad in "$root/missing-tls.sql" "$root/failed-tls.sql"; do
    if restore_postgres "$root/pre-gap.sql" '1|1|1|1|1|1|1' '' "$migration" "$bad" >"$root/tls-failed.log" 2>&1; then
        echo 'accepted missing or failing TLS migration' >&2
        exit 1
    fi
    [[ $(pg -c "$gap_sql") == 't|t|1|1' && $(pg -c "$version_sql") == 22 && $(pg -c "$tls_sql") == tls ]]
done

restore_postgres "$root/pre-gap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls"
[[ $(pg -c "$gap_sql") == 'f|f|1|1' && $(pg -c "$version_sql") == 22 ]]
[[ $(pg -c 'SELECT count(*) FROM public.goose_db_version WHERE version_id IN (21,22) AND is_applied') == 2 ]]
restore_postgres "$root/gap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls"
[[ $(pg -c "$gap_sql") == 't|t|1|1' && $(pg -c "$version_sql") == 22 ]]
pg -c "UPDATE luminor.sip_trace_message SET diagnostic_transport = 'tls', diagnostic_sip_bytes = 432"
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/tls.dump"
prepare_postgres_restore "$root/tls.dump" "$root/tls.sql"
restore_postgres "$root/tls.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls"
[[ $(pg -c "$version_sql") == 22 && $(pg -c "$tls_sql") == tls ]]
if runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" down-to 21 >"$root/tls-down.log" 2>&1; then
    echo 'down migration accepted while TLS diagnostics still exist' >&2
    exit 1
fi
[[ $(pg -c "$version_sql") == 22 && $(pg -c "$tls_sql") == tls ]]
printf 'P8 POSTGRESQL SIP TLS DIAGNOSTIC RESTORE 20/21/22 PASS\n'

migration_pcap=$migration_dir/00023_packet_capture_permissions.sql
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" up-to 23
pcap_grants_sql="SELECT string_agg(permission, ',' ORDER BY permission)
    FROM luminor.role_permissions WHERE role_name = 'admin' AND permission LIKE 'packetcapture:%'"
pcap_defaults='packetcapture:delete,packetcapture:download,packetcapture:read,packetcapture:start,packetcapture:stop'
pg -c "INSERT INTO luminor.audit_events (event_type, packet_capture_id)
    VALUES ('packetcapture.download', repeat('b', 32))"
pcap_audit_sql="SELECT event_type || ':' || packet_capture_id FROM luminor.audit_events WHERE packet_capture_id IS NOT NULL"
audit_record=packetcapture.download:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
if restore_postgres "$root/tls.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$root/missing-pcap.sql" >"$root/pcap-failed.log" 2>&1; then
    echo 'accepted missing Packet Capture migration' >&2
    exit 1
fi
grep -Fq 'Packet Capture restore requires the installed migration 23' "$root/pcap-failed.log"
[[ $(pg -c "$version_sql") == 23 && $(pg -c "$pcap_audit_sql") == "$audit_record" ]]

for dump in pre-gap gap tls; do
    restore_postgres "$root/$dump.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap"
    [[ $(pg -c "$version_sql") == 23 && $(pg -c "$pcap_grants_sql") == "$pcap_defaults" ]]
    [[ -z $(pg -c "$pcap_audit_sql") ]]
done
pg -c "INSERT INTO luminor.audit_events (event_type, packet_capture_id)
    VALUES ('packetcapture.download', repeat('b', 32));
    DELETE FROM luminor.role_permissions WHERE role_name = 'admin' AND permission = 'packetcapture:read'"
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/pcap.dump"
prepare_postgres_restore "$root/pcap.dump" "$root/pcap.sql"
pg -c 'DELETE FROM luminor.audit_events'
restore_postgres "$root/pcap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap"
[[ $(pg -c "$version_sql") == 23 && $(pg -c "$pcap_audit_sql") == "$audit_record" ]]
[[ $(pg -c "$pcap_grants_sql") == "${pcap_defaults/,packetcapture:read/}" ]]

migration_initial=$migration_dir/00024_initial_password.sql
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" up-to 24
restore_postgres "$root/pcap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap" "$migration_initial"
[[ $(pg -c "$version_sql") == 24 && $(pg -c "$pcap_audit_sql") == "$audit_record" ]]
pg -c "INSERT INTO luminor.users (username, password_hash, role_name) VALUES ('admin', '\$argon2id\$activated', 'admin')"
runuser -u postgres -- pg_dump --host="$socket" --no-owner --no-acl --format=custom luminor_alpha >"$root/activated.dump"
prepare_postgres_restore "$root/activated.dump" "$root/activated.sql"
pg -c "UPDATE luminor.users SET password_hash = '\$argon2id\$changed' WHERE username = 'admin'"
restore_postgres "$root/activated.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap" "$migration_initial"
[[ $(pg -c "SELECT password_hash, password_change_required FROM luminor.users WHERE username = 'admin'") == '$argon2id$activated|f' ]]

pg -c 'INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (26, true)'
if restore_postgres "$root/pcap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap" >"$root/pcap-future.log" 2>&1; then
    echo 'accepted a known Packet Capture backup on a newer destination' >&2
    exit 1
fi
grep -Fq 'destination PostgreSQL schema is newer than this restore' "$root/pcap-future.log"
[[ $(pg -c "$version_sql") == 26 && $(pg -c "$pcap_audit_sql") == "$audit_record" ]]
runuser -u postgres -- dropdb --host="$socket" luminor_alpha
runuser -u postgres -- createdb --host="$socket" luminor_alpha
runuser -u postgres -- "$goose" -dir "$migration_dir" postgres "$dsn" up-to 20
if restore_postgres "$root/pcap.sql" '1|1|1|1|1|1|1' '' "$migration" "$migration_tls" "$migration_pcap" >"$root/pcap-newer-source.log" 2>&1; then
    echo 'accepted a Packet Capture backup newer than the destination' >&2
    exit 1
fi
grep -Fq 'destination cannot restore a newer PostgreSQL schema' "$root/pcap-newer-source.log"
[[ $(pg -c "$version_sql") == 20 && $(pg -c "SELECT count(*) FROM luminor.audit_events") == 0 ]]
printf 'P8 POSTGRESQL PACKET CAPTURE RESTORE 20/21/22/23 PASS\n'
printf 'POSTGRESQL INITIAL PASSWORD RESTORE 23/24 PASS\n'

postgres --version
printf 'P8 POSTGRESQL RESTORE TRANSACTION PASS\n'
