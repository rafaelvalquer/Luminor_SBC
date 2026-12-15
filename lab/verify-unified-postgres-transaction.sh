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
    postgres "host=$socket port=5432 dbname=luminor_alpha user=postgres sslmode=disable" up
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
postgres --version
printf 'P8 POSTGRESQL RESTORE TRANSACTION PASS\n'
