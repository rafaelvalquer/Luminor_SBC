#!/usr/bin/env bash
# Exercise the installed spool identities in an offline disposable container.
set -euo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 && $EUID == 0 && -f /.dockerenv ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
mountpoint -q /journal
[[ $(stat -c %d /journal) != "$(stat -c %d /)" ]]
[[ -z $(find /journal -mindepth 1 -maxdepth 1 -print -quit) && ! -e /run/luminor-cdr-metrics && ! -L /run/luminor-cdr-metrics ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
package=$(realpath -e -- "$1")
goose=$(realpath -e -- "$2")
evidence=$(realpath -e -- "$3")
work=$(mktemp -d /var/tmp/luminor-r2-identities.XXXXXXXX)
chmod 0755 "$work"
spool_pid=
pg_running=0
pg=/usr/lib/postgresql/17/bin
cleanup() {
    if [[ $spool_pid ]]; then kill "$spool_pid" 2>/dev/null || true; wait "$spool_pid" || true; fi
    if ((pg_running)); then runuser -u postgres -- "$pg/pg_ctl" -D "$work/pg" -m fast -w stop >/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
for group in luminor-cdr-metrics luminor-sbc-evi; do
    getent group "$group" >/dev/null || groupadd --system "$group"
done
id luminor_cdr_writer >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin luminor_cdr_writer
producer_uid=$(id -u opensips)
reader_uid=$(id -u luminor_cdr_writer)
evi_gid=$(getent group luminor-sbc-evi | cut -d: -f3)
metrics_gid=$(getent group luminor-cdr-metrics | cut -d: -f3)
[[ $producer_uid != "$reader_uid" && $producer_uid != 0 && $reader_uid != 0 ]]
producer=(setpriv --reuid="$producer_uid" --regid="$(id -g opensips)" --groups="$evi_gid,$metrics_gid" --no-new-privs)
reader=(setpriv --reuid="$reader_uid" --regid="$metrics_gid" --groups="$evi_gid" --no-new-privs)
"${producer[@]}" id
"${reader[@]}" id
dpkg-deb -x "$package" "$work/pkg"
spool=$work/pkg/opt/luminor/sbc/bin/luminor-cdr-spool
[[ -x $spool ]]
for stream in cdr routing; do
    install -d -m0750 -o "$producer_uid" -g "$evi_gid" "/journal/$stream"
    install -m0640 -o "$producer_uid" -g "$evi_gid" /dev/null "/journal/$stream/events.log"
done
install -d -m0700 -o "$reader_uid" -g "$metrics_gid" "$work/state" "$work/routing" "$work/admission" /run/luminor-cdr-metrics
install -d -m0750 -o "$reader_uid" -g "$evi_gid" "$work/evi"
install -d -m0700 -o postgres -g postgres "$work/pg"
install -d -m0755 -o postgres -g postgres "$work/db"
runuser -u postgres -- "$pg/initdb" -D "$work/pg" --auth-local=peer --auth-host=reject >"$evidence/pg-init.log"
cat >>"$work/pg/postgresql.conf" <<EOF
listen_addresses = ''
unix_socket_directories = '$work/db'
fsync = on
synchronous_commit = on
EOF
start_pg() {
    runuser -u postgres -- "$pg/pg_ctl" -D "$work/pg" -l "$work/pg/server.log" -w start >/dev/null
    pg_running=1
}
stop_pg() {
    runuser -u postgres -- "$pg/pg_ctl" -D "$work/pg" -m fast -w stop >/dev/null
    pg_running=0
}
start_pg
runuser -u postgres -- "$pg/createdb" -h "$work/db" fixture
runuser -u postgres -- "$goose" -dir "$repo/database/migrations" postgres "host=$work/db dbname=fixture user=postgres sslmode=disable" up >"$evidence/pg-migrations.log" 2>&1
query() { runuser -u postgres -- "$pg/psql" -h "$work/db" -d fixture -XAt -v ON_ERROR_STOP=1 "$@"; }
query -c 'CREATE ROLE luminor_cdr_writer LOGIN; GRANT CONNECT ON DATABASE fixture TO luminor_cdr_writer; GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer; GRANT SELECT, INSERT ON luminor.call_routing_attempt TO luminor_cdr_writer;' >/dev/null
printf 'host=%s/db dbname=fixture user=luminor_cdr_writer sslmode=disable\n' "$work" >"$work/dsn"
chown "$reader_uid:$metrics_gid" "$work/dsn"
start_spool() {
    "${reader[@]}" "$spool" --node fixture-node --state-dir "$work/state" \
        --admission-socket "$work/admission/events.sock" --metrics-socket /run/luminor-cdr-metrics/metrics.sock \
        --evi-socket "$work/evi/events.sock" --evi-journal /journal/cdr/events.log \
        --routing-journal /journal/routing/events.log --routing-state-dir "$work/routing" \
        --evi-uid "$producer_uid" --evi-gid "$evi_gid" --db-url-file "$work/dsn" >"$evidence/spool-$1.log" 2>&1 &
    spool_pid=$!
}
stop_spool() { kill "$spool_pid"; wait "$spool_pid"; spool_pid=; }
verify() { "${producer[@]}" "$spool" verify-active-routing-r2 /journal/routing/events.log >/dev/null 2>&1; }
wait_for() {
    for _ in {1..100}; do if "$@"; then return; fi; sleep .2; done
    echo "FAIL waiting for $*" >&2; return 1
}
append() {
    local call=$1
    local row="r2|fixture-node|$(printf '%032d' 0)|$call|1|1800000000|42|pbx|route-1|-|direct|192.0.2.25|5061|-|-|0|operator-2|$(printf '%064d' 0)"
    "${producer[@]}" bash -c 'printf "%s\n" "$1" >> /journal/routing/events.log' _ "$row"
}
count() { [[ $(query -c 'SELECT count(*) FROM luminor.call_routing_attempt') == "$1" ]]; }
cursor_at_eof() {
    python3 - "$work/routing/.evi-journal-cursor" /journal/routing/events.log <<'PY'
import json
import sys
from pathlib import Path

cursor, journal = map(Path, sys.argv[1:])
if not cursor.is_file():
    sys.exit(1)
position = json.loads(cursor.read_text())
info = journal.stat()
sys.exit(int((position["Device"], position["Inode"], position["Offset"]) !=
             (info.st_dev, info.st_ino, info.st_size)))
PY
}
queued() { [[ $(find "$work/routing" -maxdepth 1 -name '*.cdr' | wc -l) == 1 ]] && cursor_at_eof; }
drained() { [[ -z $(find "$work/routing" -maxdepth 1 -name '*.cdr' -print -quit) ]] && cursor_at_eof; }
start_spool first
wait_for verify
[[ $(awk '/^Uid:/ {print $3}' "/proc/$spool_pid/status") == "$reader_uid" ]]
[[ $(awk '/^Gid:/ {print $3}' "/proc/$spool_pid/status") == "$metrics_gid" ]]
[[ $(stat -c '%u:%g:%a' /run/luminor-cdr-metrics) == "$reader_uid:$metrics_gid:750" ]]
[[ $(stat -c '%u:%g:%a' /run/luminor-cdr-metrics/metrics.sock) == "$reader_uid:$metrics_gid:660" ]]
echo 'PASS separate service identities and active routing capability'
stop_pg
append "$(printf '%064d' 1)"
wait_for queued
stop_spool
[[ -f $work/routing/.evi-journal-cursor ]]
sha256sum /journal/routing/events.log "$work/routing/.evi-journal-cursor" "$work/routing/"*.cdr >"$evidence/pending.sha256"
start_pg
start_spool recovered
wait_for verify
wait_for count 1
wait_for drained
append "$(printf '%064d' 2)"
wait_for count 2
wait_for drained
stop_spool
start_spool restarted
wait_for verify
wait_for count 2
wait_for drained
stop_spool
query -c "SELECT logical_call, facts->>'egress_trunk', facts->>'profile_sha256' FROM luminor.call_routing_attempt ORDER BY logical_call" >"$evidence/facts.txt"
for call in 1 2; do
    grep -Fxq "$(printf '%064d' "$call")|operator-2|$(printf '%064d' 0)" "$evidence/facts.txt"
done
[[ $(wc -l <"$evidence/facts.txt") == 2 ]]
echo 'PASS queued r2 replay and second event across process restarts; exactly two PostgreSQL facts'
