#!/usr/bin/env bash
# Rebuild an isolated PostgreSQL projection from the CDR journal retained after boot.
set -euo pipefail
umask 077
if [[ $# != 3 || $EUID != 0 ]]; then
    echo "Uso como root: unshare --mount --net --pid --fork $0 ROOTFS FIXTURE PROVA" >&2
    exit 2
fi
root=$(realpath -e -- "$1")
fixture=$(realpath -e -- "$2")
proof=$(realpath -e -- "$3")
[[ $root == /var/tmp/luminor-native-perf.*/rootfs && -f $root/.luminor-profile-f-root ]]
[[ $fixture == /var/tmp/luminor-rc1-systemd-input.* && -f $fixture/cdr-spool.sha256 ]]
[[ $proof == /var/tmp/luminor-rc1-systemd-transition.*/proof && $(cat "$proof/vm-exercise.status") == 0 ]]
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(readlink /proc/self/ns/mnt) != "$(readlink /proc/1/ns/mnt)" ]]
[[ $(ip -o link show | awk -F ': ' '{print $2}') == lo ]]
mount --make-rprivate /
(cd "$fixture" && sha256sum --strict --quiet --check cdr-spool.sha256)
expected_journal=$(python3 -B -c 'import json,sys;print(json.load(sys.stdin)["runtime_evidence"]["ordinary_cdr_v1"]["journal_sha256"])' < "$proof/queue-result.json")
[[ $expected_journal =~ ^[a-f0-9]{64}$ ]]
printf '%s  %s\n' "$expected_journal" "$proof/ordinary-observability/cdr/events.log" | sha256sum --strict --quiet -c -

work=$(mktemp -d /dev/shm/luminor-rc1-replay.XXXXXXXX)
guest=$work/root
mkdir "$guest"
cleanup_mounts() {
    if mountpoint -q "$guest"; then umount -R "$guest"; fi
    rmdir "$guest" "$work"
}
trap cleanup_mounts EXIT
mount --bind "$root" "$guest"
mount -o remount,bind,ro "$guest"
for path in dev opt mnt; do
    case $path in dev) source=/dev;; opt) source=$fixture;; mnt) source=$proof;; esac
    mount --bind "$source" "$guest/$path"
    mount -o remount,bind,ro "$guest/$path"
done
mount -t proc -o nosuid,nodev,noexec proc "$guest/proc"
mount -t tmpfs -o mode=0755,nosuid,nodev,size=256m tmpfs "$guest/run"
mount -t tmpfs -o mode=1777,nosuid,nodev,size=32m tmpfs "$guest/tmp"

chroot "$guest" /usr/bin/env -i PATH=/usr/lib/postgresql/17/bin:/usr/sbin:/usr/bin:/bin \
    EXPECTED_JOURNAL="$expected_journal" /bin/bash -s <<'GUEST'
set -euo pipefail
umask 077
test -x /usr/lib/postgresql/17/bin/initdb
base=/run/rc1-cdr-replay
export PGHOST=$base/socket PGUSER=postgres PGDATABASE=rc1_replay
install -d -m 0755 "$base"
install -d -m 0755 -o postgres -g postgres "$PGHOST"
install -d -m 0700 -o postgres -g postgres "$base/db"
install -d -m 0750 -o nobody -g nogroup "$base/journal"
install -m 0640 -o nobody -g nogroup /mnt/ordinary-observability/cdr/events.log "$base/journal/events.log"
install -m 0555 /opt/bin/cdr-spool "$base/cdr-spool"
runuser -u postgres -- initdb -D "$base/db" --auth-local=peer --auth-host=reject --no-locale >/dev/null
cat >> "$base/db/pg_ident.conf" <<'MAP'
cdr_lab nobody cdr_lab
MAP
sed -i '1i local all cdr_lab peer map=cdr_lab' "$base/db/pg_hba.conf"
runuser -u postgres -- pg_ctl -D "$base/db" -o "-h '' -k $PGHOST" -l "$base/db/server.log" -w start >/dev/null
spool=
stop_spool() {
    if [[ -n $spool ]]; then
        kill -TERM "$spool" 2>/dev/null || true
        wait "$spool" || true
        spool=
    fi
}
cleanup() {
    stop_spool
    runuser -u postgres -- pg_ctl -D "$base/db" -m fast -w stop >/dev/null
}
trap cleanup EXIT
runuser -u postgres -- createdb "$PGDATABASE"
query() {
    runuser -u postgres -- psql -XqAt -v ON_ERROR_STOP=1 "$@"
}
for migration in /opt/repo/database/migrations/*.sql; do
    args=(--single-transaction)
    if grep -q '^-- +goose NO TRANSACTION' "$migration"; then args=(); fi
    awk '/^-- \+goose Down/ {exit} {print}' "$migration" | query "${args[@]}" -f -
done
query <<'SQL'
CREATE ROLE cdr_lab LOGIN;
GRANT USAGE ON SCHEMA luminor TO cdr_lab;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session, luminor.cdr_milestone TO cdr_lab;
GRANT UPDATE (observed_us, sip_response, producer_sequence) ON luminor.cdr_milestone TO cdr_lab;
SQL
printf 'host=%s dbname=%s user=cdr_lab sslmode=disable\n' "$PGHOST" "$PGDATABASE" > "$base/cdr-dsn"
chown nobody:nogroup "$base/cdr-dsn"
chmod 0400 "$base/cdr-dsn"

project() {
    local state=$1 attempt
    install -d -m 0700 -o nobody -g nogroup "$state" "$state-admission" "$state-metrics" "$state-evi"
    runuser -u nobody -- "$base/cdr-spool" --node ordinary-systemd-lab --state-dir "$state" \
        --db-url-file "$base/cdr-dsn" --admission-socket "$state-admission/events.sock" \
        --metrics-socket "$state-metrics/events.sock" --evi-socket "$state-evi/events.sock" \
        --evi-journal "$base/journal/events.log" --evi-uid "$(id -u nobody)" --evi-gid "$(id -g nobody)" \
        > "$state.log" 2>&1 &
    spool=$!
    for ((attempt=0; attempt<100; attempt++)); do
        kill -0 "$spool" 2>/dev/null || { cat "$state.log" >&2; return 1; }
        if [[ -S $state-metrics/events.sock && -s $state/.evi-journal-cursor ]] &&
            python3 -B - "$state/.evi-journal-cursor" "$base/journal/events.log" "$state-metrics/events.sock" <<'PYTHON'
import http.client
import json
from pathlib import Path
import socket
import sys
cursor = json.loads(Path(sys.argv[1]).read_bytes())
size = Path(sys.argv[2]).stat()
if (cursor["Device"], cursor["Inode"], cursor["Offset"]) != (size.st_dev, size.st_ino, size.st_size):
    sys.exit(1)
with socket.socket(socket.AF_UNIX) as peer:
    peer.settimeout(1)
    peer.connect(sys.argv[3])
    peer.sendall(b"GET /metrics HTTP/1.0\r\nHost: localhost\r\n\r\n")
    response = http.client.HTTPResponse(peer)
    response.begin()
    assert response.status == 200
    sys.exit(b"luminor_sbc_cdr_spool_pending_events 0" not in response.read().splitlines())
PYTHON
        then
            if [[ $(query -c 'SELECT count(*) FROM luminor.cdr_event') == 15 ]]; then
                return 0
            fi
        fi
        sleep .1
    done
    cat "$state.log" >&2
    return 1
}
snapshot() {
    query <<'SQL'
SELECT jsonb_build_object(
    'events', (SELECT count(*) FROM luminor.cdr_event),
    'sessions', (SELECT count(*) FROM luminor.commercial_session),
    'milestones', (SELECT count(*) FROM luminor.cdr_milestone),
    'fingerprint', md5(
        (SELECT jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r))::text FROM luminor.cdr_event r) ||
        (SELECT jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r))::text FROM luminor.commercial_session r) ||
        (SELECT jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r))::text FROM luminor.cdr_milestone r)
    )
);
SQL
}
project "$base/spool"
snapshot > "$base/first.json"
stop_spool
project "$base/spool"
snapshot > "$base/restart.json"
stop_spool
project "$base/replay"
stop_spool
snapshot > "$base/replay.json"
cmp "$base/first.json" "$base/restart.json"
cmp "$base/first.json" "$base/replay.json"
python3 -B - "$base/first.json" "$base/journal/events.log" "$base/cdr-spool" <<'PYTHON'
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
projection, journal, binary = map(Path, sys.argv[1:])
rows = json.loads(projection.read_bytes())
assert (rows["events"], rows["sessions"], rows["milestones"]) == (15, 3, 15)
journal_sha256 = sha256(journal.read_bytes()).hexdigest()
assert journal_sha256 == os.environ["EXPECTED_JOURNAL"]
print(json.dumps({
    "status": "PASS_RESTORED_CDR_PROJECTION_REPLAY",
    "projection": rows,
    "journal_sha256": journal_sha256,
    "spool_sha256": sha256(binary.read_bytes()).hexdigest(),
    "restart_with_cursor_equal": True,
    "full_replay_with_new_cursor_equal": True,
    "original_database_reused": False,
    "pending_events_after_each_replay": 0,
}, sort_keys=True))
PYTHON
GUEST
