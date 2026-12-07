#!/usr/bin/env bash
# Restore an Alpha backup in a disposable PostgreSQL 17 cluster.
set -euo pipefail
umask 077

if (( EUID != 0 || $# != 1 )); then
    echo 'Usage: sudo bash lab/verify-alpha-restore.sh BACKUP' >&2
    exit 2
fi
backup=$(realpath -e -- "$1")
test -f "$backup"

if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]]; then
    exec unshare --net -- "$BASH" "$0" "$backup"
fi
[[ $(ip -o link show | wc -l) -eq 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]

pg=/usr/lib/postgresql/17/bin
work=$(mktemp -d /var/tmp/luminor-alpha-restore.XXXXXXXX)
running=0
cleanup() {
    if (( running )); then
        if ! runuser -u postgres -- "$pg/pg_ctl" -D "$work/data" -m fast -w stop >/dev/null; then
            echo "Could not stop the disposable PostgreSQL cluster in $work" >&2
            exit 1
        fi
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0711 "$work"
install -d -o postgres -g postgres -m 0700 "$work/data" "$work/socket"
runuser -u postgres -- "$pg/initdb" -D "$work/data" -A peer --no-instructions >/dev/null
runuser -u postgres -- "$pg/pg_ctl" -D "$work/data" -l "$work/data/server.log" -w start \
    -o "-c listen_addresses='' -c unix_socket_directories=$work/socket -p 55432 -c shared_buffers=16MB" >/dev/null
running=1

pg_run() {
    local command=$1
    shift
    runuser -u postgres -- env -i PATH=/usr/bin:/bin PGHOST="$work/socket" PGPORT=55432 \
        PGUSER=postgres "$pg/$command" "$@"
}
pg_run psql -X -v ON_ERROR_STOP=1 -d postgres -qAt -c 'CREATE ROLE luminor_alpha_api NOLOGIN'
pg_run createdb -T template0 luminor_alpha_restore
if ! pg_run pg_restore --exit-on-error --single-transaction --dbname=luminor_alpha_restore \
    <"$backup" 2>"$work/restore.log"; then
    echo 'Restore failed in the disposable cluster.' >&2
    exit 1
fi

pg_run psql -X -v ON_ERROR_STOP=1 -d luminor_alpha_restore -qAt <<'SQL'
DO $$
BEGIN
    IF current_setting('listen_addresses') <> ''
       OR NOT EXISTS (SELECT FROM public.goose_db_version WHERE is_applied AND version_id > 0)
       OR NOT EXISTS (SELECT FROM luminor.users WHERE role_name = 'admin' AND enabled)
       OR NOT EXISTS (SELECT FROM luminor.configuration_revisions)
       OR NOT has_table_privilege('luminor_alpha_api', 'luminor.configuration_revisions', 'SELECT')
       OR EXISTS (
           SELECT FROM luminor.configuration_revisions
           WHERE encode(sha256(profile), 'hex') <> profile_sha256
              OR encode(sha256(convert_to(opensips_config, 'UTF8')), 'hex') <> opensips_sha256
       ) THEN
        RAISE EXCEPTION 'Restored identity, grants or revision hashes did not match';
    END IF;
END
$$;
SELECT 'schema=' || max(version_id) FROM public.goose_db_version WHERE is_applied;
SELECT 'revisions_verified=' || count(*) FROM luminor.configuration_revisions;
SQL
sha256sum -- "$backup" | awk '{print "archive_sha256=" $1}'
echo 'PASS: restored administrator, API grants and configuration hashes'
