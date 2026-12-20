#!/usr/bin/env bash
# Validate deferred W2 with live Unix HEP in a disposable systemd container.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 6 && $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
systemd-detect-virt --container --quiet
[[ $(ls /sys/class/net) == lo && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
candidate=$(realpath -e -- "$1")
engine=$(realpath -e -- "$2")
spool=$(realpath -e -- "$3")
checker=$(realpath -e -- "$4")
proof=$(realpath -m -- "$5")
codec=$6
[[ $codec == PCMA || $codec == PCMU ]]
[[ -x $candidate/opensips && -d $candidate/modules && -x $engine && -x $spool && -x $checker ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
pg=/usr/lib/postgresql/17/bin
mkdir -m 0700 -- "$proof"
stage=$(mktemp -d /var/lib/luminor-deferred-w2.XXXXXXXX)
tag=${stage##*.}
capture=luminor-deferred-capture-$tag.service
admission=luminor-deferred-admission-$tag.service
ingress_dir=luminor-deferred-ingress-$tag
admission_dir=luminor-deferred-admission-$tag
state_dir=luminor-deferred-state-$tag
ingress="/run/$ingress_dir/hep.sock"
state="/var/lib/$state_dir"
pg_ready=0
units_written=0

cleanup() {
    local status=$?
    local stopped=1
    if (( units_written )); then
        systemctl stop "$capture" "$admission" || { stopped=0; status=1; }
        journalctl --no-pager -o cat -u "$capture" >"$proof/capture.log" || status=1
        journalctl --no-pager -o cat -u "$admission" >"$proof/admission.log" || status=1
    fi
    if (( pg_ready )); then
        runuser -u postgres -- "$pg/pg_ctl" -D "$stage/db" -m fast -w stop >/dev/null || { stopped=0; status=1; }
    fi
    if (( stopped )) && [[ $stage =~ ^/var/lib/luminor-deferred-w2\.[A-Za-z0-9]+$ ]]; then
        if (( units_written )); then
            rm -f -- "/run/systemd/system/$capture" "/run/systemd/system/$admission"
            systemctl daemon-reload || status=1
            rm -rf -- "$state" "/run/$admission_dir" "/run/$ingress_dir"
        fi
        rm -rf -- "$stage"
    else
        status=1
    fi
    if (( status && units_written )); then
        tail -n 12 "$proof/capture.log" "$proof/admission.log"
    fi
    printf 'DEFERRED_W2_SYSTEMD_STATUS=%d\n' "$status"
    exit "$status"
}
trap cleanup EXIT

chmod 0755 "$stage"
publisher_uid=$(id -u opensips)
capture_uid=$(id -u postgres)
publisher_gid=$(id -g postgres)
[[ $publisher_uid != "$capture_uid" && $publisher_uid != 0 && $capture_uid != 0 ]]
install -m 0755 "$spool" "$stage/luminor-cdr-spool"
install -m 0755 "$engine" "$stage/rtpengine-real"
install -m 0755 "$checker" "$stage/cdrspool.test"
printf '#!/bin/bash\nexec setpriv --reuid=opensips --regid=opensips --groups=%s -- %q "$@"\n' \
    "$publisher_gid" "$stage/rtpengine-real" >"$stage/rtpengine"
chmod 0755 "$stage/rtpengine"
cat >"$stage/rtcp-w2.env" <<ENV
LUMINOR_CDR_NODE=fixture-node
LUMINOR_RTCP_CAPTURE_ID=271
LUMINOR_RTCP_PUBLISHER_UID=$publisher_uid
LUMINOR_RTCP_PUBLISHER_GID=$publisher_gid
ENV

for path in "/run/systemd/system/$capture" "/run/systemd/system/$admission" "$state" \
    "/run/$ingress_dir" "/run/$admission_dir"; do
    [[ ! -e $path && ! -L $path ]]
done
units_written=1
install -d -m 0700 -o postgres -g postgres "/run/$admission_dir"
for kind in capture admission; do
    if [[ $kind == capture ]]; then unit=$capture; else unit=$admission; fi
    sed -e "s@/opt/luminor/sbc/bin/luminor-cdr-spool@$stage/luminor-cdr-spool@g" \
        -e "s@/etc/luminor/sbc/rtcp-w2.env@$stage/rtcp-w2.env@g" \
        -e "s@/etc/luminor/sbc/cdr-postgres-dsn@$stage/dsn@g" \
        -e "s@luminor-sbc-rtcp-admission.service@$admission@g" \
        -e "s@luminor-rtcp-ingress@$ingress_dir@g" \
        -e "s@luminor-rtcp-admission@$admission_dir@g" \
        -e "s@StateDirectory=luminor-rtcp-capture@StateDirectory=$state_dir@g" \
        -e "s@/var/lib/luminor-rtcp-capture@/var/lib/$state_dir@g" \
        -e 's@User=luminor_cdr_writer@User=postgres@' \
        -e 's@Group=luminor-rtcp-hep@Group=postgres@' \
        -e 's@Groups=luminor-rtcp-hep@Groups=postgres@' \
        -e '/^\(Wants\|After\)=postgresql@17-main.service$/d' \
        -e '/^Type=exec$/a PrivateNetwork=yes' \
        "$repo/infrastructure/systemd/luminor-sbc-rtcp-$kind.service" >"/run/systemd/system/$unit"
done
systemd-analyze verify "/run/systemd/system/$capture" "/run/systemd/system/$admission"
systemctl daemon-reload
assert_admission_down() {
    [[ $(systemctl show "$admission" -p ActiveState --value) == inactive &&
        ! -S /run/$admission_dir/rtcp.sock ]]
}
systemctl start "$capture"
assert_admission_down
pid=$(systemctl show "$capture" -p MainPID --value)
first_capture=$(systemctl show "$capture" -p InvocationID --value)
[[ -n $first_capture ]]
[[ $pid -gt 0 && ! /proc/"$pid"/ns/net -ef /proc/1/ns/net ]]
[[ -S $ingress && $(stat -c '%u:%g:%a' "$ingress") == "$capture_uid:$publisher_gid:660" ]]
printf 'PUBLISHER_UID=%s CAPTURE_UID=%s SOCKET_GID=%s\n' "$publisher_uid" "$capture_uid" "$publisher_gid"

export PATH="$candidate:$PATH"
export LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 LUMINOR_LAB_W2_DEFERRED_HEP=1
export LUMINOR_LAB_W2_DEFERRED_UNIX_SOCKET="$ingress" LUMINOR_LAB_W2_DEFERRED_CODEC="$codec"
unshare -mn --propagation private -- bash "$repo/lab/run-p2-deferred-reinvite.sh" \
    "$candidate/modules" "$stage/rtpengine" "$proof/call" deferred >"$proof/sip.log" 2>&1 ||
    { tail -n 28 "$proof/sip.log"; exit 1; }
grep -Fxq 'W2_HEP_TRANSPORT=unix' "$proof/sip.log"
[[ ! -e $proof/call/windows.hex ]]

# A harmless datagram from the runner UID must not reach the durable queue.
python3 -B - "$ingress" <<'PY'
import socket
import sys

with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
    sender.sendto(b"fixture credential control", sys.argv[1])
PY
queue_count() { find "$state" -maxdepth 1 -type f -name '*.cdr' | wc -l; }
queue_hashes() { (cd "$state" && sha256sum -- *.cdr | LC_ALL=C sort); }
for _ in {1..50}; do
    if [[ $(queue_count) == 88 ]] &&
            journalctl --no-pager -o cat -u "$capture" | grep -F 'RTCP admission unavailable' >/dev/null; then
        break
    fi
    sleep .1
done
assert_admission_down
systemctl stop "$capture"
[[ $(queue_count) == 88 ]]
journalctl --no-pager -o cat -u "$capture" >"$proof/capture-before.log"
grep -Fq 'RTCP admission unavailable' "$proof/capture-before.log"
grep -Eq 'durable_submissions=88 wrong_source=1' "$proof/capture-before.log"
grep -Eq 'transport_errors=[1-9][0-9]* pending=88' "$proof/capture-before.log"
queue_hashes >"$proof/queue-before.sha256"
install -d -m 0700 "$proof/call/capture-queue"
cp -p -- "$state/"*.cdr "$proof/call/capture-queue/"
systemctl start "$capture"
assert_admission_down
second_capture=$(systemctl show "$capture" -p InvocationID --value)
[[ -n $second_capture && $second_capture != "$first_capture" ]]
systemctl stop "$capture"
queue_hashes >"$proof/queue-after-restart.sha256"
cmp "$proof/queue-before.sha256" "$proof/queue-after-restart.sha256"

install -d -m 0700 -o postgres -g postgres "$stage/db" "$stage/db-socket"
runuser -u postgres -- "$pg/initdb" -D "$stage/db" -A peer --no-instructions >"$proof/initdb.log"
unshare --net -- runuser -u postgres -- "$pg/pg_ctl" -D "$stage/db" -l "$stage/db/server.log" \
    -o "-c listen_addresses='' -c unix_socket_directories=$stage/db-socket -c cluster_name=luminor-cdr-proof -c fsync=on -c shared_buffers=16MB" \
    -w -t 20 start
pg_ready=1
sql() { runuser -u postgres -- "$pg/psql" -h "$stage/db-socket" -U postgres -XqAt -v ON_ERROR_STOP=1 "$@"; }
sql -c 'CREATE ROLE luminor_cdr_writer NOLOGIN;'
for migration in "$repo"/database/migrations/*.sql; do
    args=(-f -)
    if ! grep -Eq '^-- \+goose NO TRANSACTION[[:space:]]*$' "$migration"; then
        args=(--single-transaction -f -)
    fi
    sed '/^-- +goose Down/,$d' "$migration" | sql "${args[@]}"
done
sql -c 'GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer; GRANT SELECT ON luminor.cdr_milestone TO luminor_cdr_writer;'
printf "host=%s dbname=postgres user=postgres sslmode=disable options='-c role=luminor_cdr_writer'\n" "$stage/db-socket" >"$stage/dsn"
install -d -m 0700 -o postgres -g postgres "$stage/fixture" "$stage/fixture/capture-queue"
for fact in windows.w2 journal routing; do
    install -m 0600 -o postgres -g postgres "$proof/call/$fact" "$stage/fixture/$fact"
done
install -m 0600 -o postgres -g postgres "$proof/call/capture-queue/"*.cdr "$stage/fixture/capture-queue/"

run_proof() {
    local name=$1
    (cd "$stage" &&
        runuser -u postgres -- env LUMINOR_LAB_CDR_PG_SOCKET="$stage/db-socket" \
        LUMINOR_RTCP_DEFERRED_SIP_PROOF_DIR="$stage/fixture" "$stage/cdrspool.test" -test.run "^$name$" -test.v)
}
run_proof TestPostgresRTCPDeferredSIPSystemdSeed | tee "$proof/seed.log"
grep -q '^--- PASS: TestPostgresRTCPDeferredSIPSystemdSeed' "$proof/seed.log"
systemctl start "$admission"
systemctl is-active --quiet "$admission"
[[ -S /run/$admission_dir/rtcp.sock ]]
pid=$(systemctl show "$admission" -p MainPID --value)
[[ $pid -gt 0 && ! /proc/"$pid"/ns/net -ef /proc/1/ns/net ]]
systemctl start "$capture"
for _ in {1..100}; do
    stored=$(sql -c 'SELECT count(*) FROM luminor.call_media_rtcp_observation')
    pending=$(queue_count)
    if [[ $stored == 48 && $pending == 0 ]]; then break; fi
    sleep .15
done
[[ $stored == 48 && $pending == 0 ]]
systemctl stop "$capture"
journalctl --no-pager -o cat -u "$capture" >"$proof/capture-after.log"
grep -Eq 'accepted=48 .*rejected=40 .*pending=0' "$proof/capture-after.log"
run_proof TestPostgresRTCPDeferredSIPSystemdRows | tee "$proof/rows.log"
grep -q '^--- PASS: TestPostgresRTCPDeferredSIPSystemdRows' "$proof/rows.log"
printf 'CODEC=%s UNIX_HEP=88 POSTGRES_ACCEPTED=48 REJECTED_PENDING_EPOCH=40\n' "$codec"
