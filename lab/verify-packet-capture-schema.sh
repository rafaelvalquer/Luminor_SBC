#!/usr/bin/env bash
# Execute em contêiner PostgreSQL 17 sem rede, com Goose e o SQL legado original.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/lib/postgresql/17/bin:$PATH

[[ $EUID == 0 && -f /.dockerenv ]]
[[ $(find /sys/class/net -mindepth 1 -maxdepth 1 -printf '%f\n') == lo ]]
goose=${1:?caminho absoluto do binário Goose}
legacy=${2:?caminho da migração 00017_packet_capture_permissions.sql de 615a2f00}
migrations=${3:-$(dirname -- "${BASH_SOURCE[0]}")/../database/migrations}
bridge=${4:-$(dirname -- "$migrations")/migrate-alpha.sh}
[[ $goose == /* && -x $goose && -f $legacy ]]
[[ -f $bridge && $(postgres --version) == 'postgres (PostgreSQL) 17.'* ]]
postgres --version
"$goose" -version
sha256sum "$legacy" "$migrations/00023_packet_capture_permissions.sql"

root=$(mktemp -d)
trap '
    runuser -u postgres -- pg_ctl -D "$root/data" -m fast -w stop >/dev/null 2>&1 || :
    rm -rf -- "$root"
' EXIT
chmod 0711 "$root"
install -d -o postgres -g postgres -m 0700 "$root/data" "$root/socket"
install -d -m 0755 "$root/legacy" "$root/repair" "$root/pcap"
install -m 0644 "$legacy" "$root/legacy/00017_packet_capture_permissions.sql"
cp "$migrations"/000{01..15}_*.sql "$root/legacy/"
chmod 0644 "$root/legacy/"*.sql
install -m 0644 "$migrations/00017_call_media_rtcp_observation.sql" "$root/repair/"
install -m 0644 "$migrations"/000{01..23}_*.sql "$root/pcap/"
migrations=$root/pcap

runuser -u postgres -- initdb -D "$root/data" --no-locale --auth-local=peer --auth-host=reject >/dev/null
runuser -u postgres -- pg_ctl -D "$root/data" -l "$root/data/server.log" -w start \
    -o "-c cluster_name=luminor_pcap_schema -c listen_addresses= -k $root/socket"

pg() {
    local db=$1
    shift
    runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -h "$root/socket" -d "$db" "$@"
}

migrate() {
    local db=$1 dir=$2
    shift 2
    runuser -u postgres -- "$goose" -dir "$dir" \
        "$@" postgres "host=$root/socket dbname=$db user=postgres sslmode=disable" "${action[@]}"
}

reconcile() {
    runuser -u postgres -- bash "$bridge" "$goose" "$migrations" \
        "host=$root/socket dbname=$1 user=postgres sslmode=disable"
}

versions="SELECT string_agg(version_id::text, ',' ORDER BY version_id) FROM public.goose_db_version WHERE is_applied"
canonical=$(seq -s, 0 23)
grants="SELECT string_agg(role_name || '/' || permission, ',' ORDER BY role_name, permission)
        FROM luminor.role_permissions WHERE permission LIKE 'packetcapture:%'"
defaults='admin/packetcapture:delete,admin/packetcapture:download,admin/packetcapture:read,admin/packetcapture:start,admin/packetcapture:stop'
reject() {
    local expected=$1
    shift
    if "$@" >"$root/rejected.log" 2>&1; then
        echo "Esperava rejeição: $expected" >&2
        exit 1
    fi
    grep -Fq -- "$expected" "$root/rejected.log" || { cat "$root/rejected.log"; exit 1; }
}

pg postgres -c 'CREATE ROLE luminor_cdr_writer; CREATE ROLE luminor_alpha_api'
for db in pcap_clean pcap_core pcap_legacy; do
    pg postgres -c "CREATE DATABASE $db"
done

reconcile pcap_clean
reconcile pcap_clean
[[ $(pg pcap_clean -c "$versions") == "$canonical" && $(pg pcap_clean -c "$grants") == "$defaults" ]]
printf 'PCAP_SCHEMA_CLEAN_PASS\n'

action=(up-to 22)
migrate pcap_core "$migrations"
pg pcap_core -c "INSERT INTO luminor.audit_events (event_type) VALUES ('core.event')"
pg postgres -c 'CREATE DATABASE pcap_drift TEMPLATE pcap_core'
pg pcap_drift -c 'ALTER TABLE luminor.audit_events ADD COLUMN packet_capture_id text CHECK (length(packet_capture_id) = 32)'
action=(up)
reject 'Packet Capture audit column is incompatible' migrate pcap_drift "$migrations"
[[ $(pg pcap_drift -c "$versions") == "$(seq -s, 0 22)" && -z $(pg pcap_drift -c "$grants") ]]
reconcile pcap_core
[[ $(pg pcap_core -c "$grants") == "$defaults" && $(pg pcap_core -c "$versions") == "$canonical" ]]
[[ $(pg pcap_core -c "SELECT event_type FROM luminor.audit_events WHERE packet_capture_id IS NULL") == core.event ]]
printf 'PCAP_SCHEMA_CORE_PASS\n'

migrate pcap_legacy "$root/legacy"
[[ $(pg pcap_legacy -c "$versions") == "$(seq -s, 0 15),17" ]]
pg pcap_legacy <<'SQL'
INSERT INTO luminor.audit_events (event_type, packet_capture_id)
    VALUES ('packetcapture.download', repeat('a', 32));
DELETE FROM luminor.role_permissions
    WHERE role_name = 'admin' AND permission = 'packetcapture:read';
INSERT INTO luminor.role_permissions (role_name, permission)
    VALUES ('admin', 'packetcapture:full'), ('operator', 'packetcapture:read');
SQL
legacy_grants=$(pg pcap_legacy -c "$grants")
legacy_audit=$(pg pcap_legacy -c 'SELECT id, event_type, packet_capture_id FROM luminor.audit_events')
version17='SELECT * FROM public.goose_db_version WHERE version_id = 17 ORDER BY id'
legacy17=$(pg pcap_legacy -c "$version17")
pg postgres -c 'CREATE DATABASE pcap_wrong_constraint TEMPLATE pcap_legacy'
pg pcap_wrong_constraint -c 'ALTER TABLE luminor.audit_events
    RENAME CONSTRAINT audit_events_packet_capture_id_check TO packet_capture_id_drift'
reject 'esquema PostgreSQL não corresponde' reconcile pcap_wrong_constraint
[[ $(pg pcap_wrong_constraint -c "$versions") == "$(seq -s, 0 15),17" ]]
[[ $(pg pcap_wrong_constraint -c "SELECT to_regclass('luminor.call_media_attempt') IS NULL") == t ]]
pg postgres -c 'CREATE DATABASE pcap_resume_16 TEMPLATE pcap_legacy'
pg postgres -c 'CREATE DATABASE pcap_resume_17 TEMPLATE pcap_legacy'
action=(up-to 17)
migrate pcap_resume_16 "$migrations" -allow-missing
migrate pcap_resume_17 "$migrations" -allow-missing
ledger=$(pg pcap_resume_17 -c 'SELECT * FROM public.goose_db_version ORDER BY id')
action=(up)
reject 'relation "luminor.call_media_rtcp_observation" does not exist' migrate pcap_resume_17 "$migrations"
[[ $(pg pcap_resume_17 -c 'SELECT * FROM public.goose_db_version ORDER BY id') == "$ledger" ]]
migrate pcap_resume_17 "$root/repair" -no-versioning
[[ $(pg pcap_resume_17 -c 'SELECT * FROM public.goose_db_version ORDER BY id') == "$ledger" ]]
for db in pcap_legacy pcap_resume_16 pcap_resume_17; do
    reconcile "$db"
    reconcile "$db"
    [[ $(pg "$db" -c "$versions") == "$canonical" && $(pg "$db" -c "$grants") == "$legacy_grants" ]]
    [[ $(pg "$db" -c "$version17") == "$legacy17" ]]
    [[ $(pg "$db" -c 'SELECT id, event_type, packet_capture_id FROM luminor.audit_events') == "$legacy_audit" ]]
    [[ $(pg "$db" -c "SELECT has_table_privilege('luminor_cdr_writer','luminor.call_media_rtcp_observation','INSERT')") == t ]]
    [[ $(pg "$db" -c "SELECT has_table_privilege('luminor_alpha_api','luminor.call_media_rtcp_observation','SELECT')") == t ]]
done
printf 'PCAP_SCHEMA_LEGACY_PASS\n'

for db in pcap_clean pcap_core pcap_legacy; do
    reject 'audit_events_packet_capture_id_check' pg "$db" -c \
        "INSERT INTO luminor.audit_events (event_type, packet_capture_id) VALUES ('pcap.test', repeat('A', 32))"
    audit=$(pg "$db" -c 'SELECT id, event_type, packet_capture_id FROM luminor.audit_events ORDER BY id')
    before=$(pg "$db" -c "$grants")
    action=(down)
    reject 'Packet Capture schema downgrade requires a pre-upgrade backup' migrate "$db" "$migrations"
    [[ $(pg "$db" -c "$versions") == "$canonical" && $(pg "$db" -c "$grants") == "$before" ]]
    [[ $(pg "$db" -c 'SELECT id, event_type, packet_capture_id FROM luminor.audit_events ORDER BY id') == "$audit" ]]
done
printf 'PCAP_SCHEMA_NEGATIVES_AND_DOWN_PASS\n'
