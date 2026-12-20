#!/usr/bin/env bash
# Run a command against a fresh PostgreSQL 17 benchmark cluster on the selected filesystem.
set -euo pipefail
umask 077

runtime=$(realpath -e "${1:?extracted Debian runtime root}")
migrations=$(realpath -e "${2:?migration directory}")
base=$(realpath -e "${3:?directory for benchmark data and evidence}")
shift 3
[[ ${1:-} == -- ]]
shift
(( $# > 0 ))
(( EUID == 0 ))
[[ $base =~ ^/[a-zA-Z0-9._/-]+$ && -d $base ]]
filesystem=$(findmnt -n -o FSTYPE --target "$base")
case $filesystem in
    tmpfs|ramfs) printf 'benchmark data requires storage outside RAM\n' >&2; exit 2 ;;
esac

pg="$runtime/usr/lib/postgresql/17/bin"
libs="$runtime/usr/lib/x86_64-linux-gnu"
for tool in initdb pg_ctl postgres psql; do [[ -x $pg/$tool ]]; done
[[ $(LD_LIBRARY_PATH=$libs "$pg/postgres" --version) == 'postgres (PostgreSQL) 17.'* ]]
shopt -s nullglob
sql_files=("$migrations"/*.sql)
(( ${#sql_files[@]} > 0 ))

work=$(mktemp -d "$base/luminor-p7-pg.XXXXXXXX")
printf 'PG_WORK=%s\n' "$work"
chmod 0711 "$work"
data="$work/data"
socket="$work/socket"
uid=$(id -u nobody)
gid=$(id -g nobody)
(( uid != 0 ))
install -d -m 0700 -o "$uid" -g "$gid" "$data" "$socket"
owner=(setpriv --reuid "$uid" --regid "$gid" --clear-groups --no-new-privs
       env -i PATH=/usr/bin:/bin LC_ALL=C "LD_LIBRARY_PATH=$libs")

started=
cleanup() {
    local code=$?
    if [[ $started ]] && "${owner[@]}" "$pg/pg_ctl" -D "$data" status >/dev/null 2>&1; then
        if ! "${owner[@]}" "$pg/pg_ctl" -D "$data" -m fast -w -t 20 stop >>"$work/lifecycle.log" 2>&1; then
            code=1
        fi
    fi
    printf '%s\n' "$code" >"$work/exit-status"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 124' TERM INT

"${owner[@]}" "$pg/initdb" -D "$data" -L "$runtime/usr/share/postgresql/17" -U postgres \
    --encoding=UTF8 --no-locale --data-checksums --auth=peer --no-instructions >"$work/initdb.log"
printf 'local all postgres peer map=luminor_bench\n' >"$data/pg_hba.conf"
printf 'luminor_bench root postgres\n' >"$data/pg_ident.conf"
if [[ ${LUMINOR_MIXED_PG_API:-0} == 1 ]]; then
    printf 'local all luminor_bench_api peer map=luminor_bench\n' >>"$data/pg_hba.conf"
    printf 'luminor_bench root luminor_bench_api\n' >>"$data/pg_ident.conf"
fi
printf 'local all all reject\n' >>"$data/pg_hba.conf"
cat >>"$data/postgresql.conf" <<EOF
listen_addresses = ''
unix_socket_directories = '$socket'
unix_socket_permissions = 0700
cluster_name = 'luminor-routing-benchmark'
fsync = on
synchronous_commit = on
full_page_writes = on
EOF
chown "$uid:$gid" "$data"/{pg_hba.conf,pg_ident.conf,postgresql.conf}
chmod 0600 "$data"/{pg_hba.conf,pg_ident.conf,postgresql.conf}

started=1
unshare --net -- "${owner[@]}" "$pg/pg_ctl" -D "$data" -l "$data/server.log" -w -t 20 start >"$work/lifecycle.log" 2>&1
[[ -S $socket/.s.PGSQL.5432 ]]
[[ $(stat -c '%a' "$socket/.s.PGSQL.5432") == 700 ]]
printf '#!/usr/bin/env bash\nexport LD_LIBRARY_PATH=%q\nexec %q "$@"\n' "$libs" "$pg/psql" >"$work/psql"
chmod 0700 "$work/psql"
psql=("$work/psql" -Xq -v ON_ERROR_STOP=1 -h "$socket" -U postgres)
settings=$("${psql[@]}" -At -d postgres -c "
SELECT current_setting('cluster_name'), current_setting('listen_addresses'),
       current_setting('fsync'), current_setting('synchronous_commit'),
       current_setting('full_page_writes'), current_setting('data_checksums'),
       inet_server_addr() IS NULL")
[[ $settings == 'luminor-routing-benchmark||on|on|on|on|t' ]]
printf '%s\n' "$settings" >"$work/settings.txt"
findmnt -n -o SOURCE,FSTYPE --target "$data" >"$work/storage.txt"

"${psql[@]}" -d postgres -c 'CREATE DATABASE routing_bench_template'
if [[ ${LUMINOR_MIXED_PG_API:-0} == 1 ]]; then
    "${psql[@]}" -d postgres -c 'CREATE ROLE luminor_bench_api LOGIN'
fi
for sql in "${sql_files[@]}"; do
    flags=(-1)
    if grep -q '^-- +goose NO TRANSACTION' "$sql"; then flags=(); fi
    sed '/^-- +goose Down/,$d' "$sql" | "${psql[@]}" "${flags[@]}" -d routing_bench_template -f - >>"$work/migrations.log" 2>&1
    printf '%s\n' "${sql##*/}" >>"$work/migrations-applied.txt"
done
"${psql[@]}" -At -d routing_bench_template -c 'SELECT count(*) FROM luminor.cdr_event' | grep -Fxq 0
pg_pid=$(head -n 1 "$data/postmaster.pid")
[[ $pg_pid =~ ^[0-9]+$ ]]
pg_cgroup=$(sed -n 's/^0::\(\/.*\)$/\1/p' "/proc/$pg_pid/cgroup")
[[ $pg_cgroup == /* ]]
printf '%s\n' "$pg_cgroup" >"$work/postgres-cgroup.txt"
export LUMINOR_BENCH_PG_SOCKET=$socket LUMINOR_BENCH_PSQL="$work/psql" LUMINOR_BENCH_PG_CGROUP=$pg_cgroup
"$@"
