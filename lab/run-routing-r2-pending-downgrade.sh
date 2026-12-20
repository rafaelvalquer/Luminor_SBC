#!/usr/bin/env bash
# Provision only the disposable offline Debian fixture used by the r2 test.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 4 && $EUID == 0 && -f /.dockerenv ]]
[[ $(find /sys/class/net -mindepth 1 -maxdepth 1 -printf '%f\n') == lo ]]
[[ ! -e /bench-pg ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
current=$(realpath -e -- "$1")
legacy=$(realpath -e -- "$2")
goose=$(realpath -e -- "$3")
evidence=$(realpath -e -- "$4")
[[ ! -e $evidence/downgrade ]]
pg=/usr/lib/postgresql/17/bin
data=$(mktemp -d /tmp/luminor-routing-r2-pg.XXXXXXXX)
chown postgres:postgres "$data"
install -d -m0755 -o postgres -g postgres /bench-pg
started=0
cleanup() {
    if ((started)); then runuser -u postgres -- "$pg/pg_ctl" -D "$data" -m fast -w stop >/dev/null || true; fi
}
trap cleanup EXIT
runuser -u postgres -- "$pg/initdb" -D "$data" --auth-local=peer --auth-host=reject >"$evidence/pg-init.log"
cat >"$data/pg_hba.conf" <<'HBA'
local all postgres peer map=luminor_bench
local all all reject
HBA
printf 'luminor_bench root postgres\nluminor_bench postgres postgres\n' >"$data/pg_ident.conf"
cat >>"$data/postgresql.conf" <<'CONF'
listen_addresses = ''
unix_socket_directories = '/bench-pg'
cluster_name = 'luminor-routing-benchmark'
fsync = on
synchronous_commit = on
CONF
runuser -u postgres -- "$pg/pg_ctl" -D "$data" -l "$data/server.log" -w start >"$evidence/pg-start.log"
started=1
"$pg/createdb" -h /bench-pg -U postgres routing_bench_template
"$goose" -dir "$repo/database/migrations" postgres 'host=/bench-pg dbname=routing_bench_template user=postgres sslmode=disable' up >"$evidence/pg-migrations.log" 2>&1
python3 -B "$repo/lab/verify-routing-r2-pending-downgrade.py" "$current" "$legacy" "$pg/psql" "$evidence/downgrade"
cat "$evidence/downgrade/result.json"
