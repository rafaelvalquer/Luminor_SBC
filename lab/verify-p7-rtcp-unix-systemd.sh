#!/usr/bin/env bash
# Run only inside the exclusive Lightsail suite with a disposable bundle.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $EUID == 0 && $# == 1 ]]
cd -- "$(realpath -e -- "$1")"
sha256sum --quiet -c --strict SHA256SUMS
here=$PWD
pg=/usr/lib/postgresql/17/bin
mkdir proof
stage=$(mktemp -d /var/lib/luminor-p7-unix-systemd.XXXXXXXX)
tag=$(basename "$stage" | cut -d. -f2)
capture=luminor-p7-rtcp-capture-$tag.service
admission=luminor-p7-rtcp-admission-$tag.service
ingress_dir=luminor-p7-rtcp-ingress-$tag
admission_dir=luminor-p7-rtcp-admission-$tag
state_dir=luminor-p7-rtcp-state-$tag
pg_ready=0
units_written=0

snapshot() {
    {
        ip -o link show
        ip -o address show | sed -E 's/[[:space:]]+valid_lft [^ ]+ preferred_lft [^ ]+//g'
        ip route show table all | sed -E 's/[[:space:]]+expires [^ ]+//g'
        ip -6 route show table all | sed -E 's/[[:space:]]+expires [^ ]+//g'
        ip netns list
        ss -H -lntu | awk '{print $1, $5, $6}'
    } | sort >"proof/$1.network"
    nft -s list ruleset >"proof/$1.firewall"
    curl -fsS -o /dev/null -w '%{http_code}\n' --max-time 3 http://127.0.0.1:8080/ >"proof/$1.alpha"
}
cleanup() {
    status=$?
    if ((units_written)); then
        systemctl stop "$capture" "$admission" >/dev/null 2>&1 || true
        journalctl --no-pager -o cat -u "$capture" >proof/capture.log || true
        journalctl --no-pager -o cat -u "$admission" >proof/admission.log || true
    fi
    if ((pg_ready)); then
        runuser -u postgres -- "$pg/pg_ctl" -D "$stage/db" -m fast -w -t 20 stop >/dev/null || status=1
    fi
    if [[ "$stage" =~ ^/var/lib/luminor-p7-unix-systemd\.[A-Za-z0-9]+$ ]]; then
        if ((units_written)); then
            rm -f -- "/run/systemd/system/$capture" "/run/systemd/system/$admission"
            systemctl daemon-reload || status=1
            rm -rf -- "/run/$ingress_dir" "/run/$admission_dir" "/var/lib/$state_dir"
        fi
        rm -rf -- "$stage"
    else
        status=1
    fi
    snapshot after || status=1
    for kind in network firewall alpha; do
        cmp -s "proof/before.$kind" "proof/after.$kind" || { printf 'HOST_CHECK_FAILED=%s\n' "$kind"; status=1; }
    done
    if ((status && units_written)); then tail -n 10 proof/capture.log proof/admission.log; fi
    printf 'SUITE_STATUS=%d\n' "$status"
    exit "$status"
}
trap cleanup EXIT
wait_capture_log() {
    local pattern=$1
    for _ in {1..30}; do
        journalctl --no-pager -o cat -u "$capture" >proof/capture.log
        if grep -E "$pattern" proof/capture.log; then return 0; fi
        sleep .1
    done
    return 1
}

snapshot before
grep -Fxq 200 proof/before.alpha
chmod 0755 "$stage"
install -d -m 0755 "$stage/modules"
install -m 0755 opensips luminor-cdr-spool cdrspool.test "$stage/"
install -m 0755 rtpengine "$stage/rtpengine-real"
install -m 0644 candidate/tm.so candidate/rtp_relay.so candidate/b2b_logic.so candidate/b2b_entities.so candidate/rtpengine.so "$stage/modules/"
publisher_uid=$(id -u opensips)
publisher_gid=$(id -g postgres)
printf '#!/bin/bash\nexec setpriv --reuid=opensips --regid=opensips --groups=%d -- %q "$@"\n' \
    "$publisher_gid" "$stage/rtpengine-real" >"$stage/rtpengine"
chmod 0755 "$stage/rtpengine"

cat >"$stage/rtcp-w2.env" <<ENV
LUMINOR_CDR_NODE=fixture-node
LUMINOR_RTCP_CAPTURE_ID=271
LUMINOR_RTCP_PUBLISHER_UID=$publisher_uid
LUMINOR_RTCP_PUBLISHER_GID=$publisher_gid
ENV
for path in "/run/systemd/system/$capture" "/run/systemd/system/$admission" "/run/$admission_dir" "/run/$ingress_dir" "/var/lib/$state_dir"; do
    [[ ! -e $path && ! -L $path ]]
done
units_written=1
install -d -m 0700 -o postgres -g postgres "/run/$admission_dir"
for kind in capture admission; do
    if [[ $kind == capture ]]; then dest=$capture; else dest=$admission; fi
    sed -e "s@/opt/luminor/sbc/bin/luminor-cdr-spool@$stage/luminor-cdr-spool@g" \
        -e "s@/etc/luminor/sbc/rtcp-w2.env@$stage/rtcp-w2.env@g" \
        -e "s@/etc/luminor/sbc/cdr-postgres-dsn@$stage/dsn@g" \
        -e "s@luminor-sbc-rtcp-admission.service@$admission@g" \
        -e "s@luminor-rtcp-ingress@$ingress_dir@g" \
        -e "s@luminor-rtcp-admission@$admission_dir@g" \
        -e "s@StateDirectory=luminor-rtcp-capture@StateDirectory=$state_dir@g" \
        -e "s@/var/lib/luminor-rtcp-capture@/var/lib/$state_dir@g" \
        -e 's@User=luminor_cdr_writer@User=postgres@' \
        -e 's@Groups=luminor-rtcp-hep@Groups=postgres@' \
        -e 's@Group=luminor-rtcp-hep@Group=postgres@' \
        -e '/^Type=exec$/a PrivateNetwork=yes' \
        "infrastructure/systemd/luminor-sbc-rtcp-$kind.service" >"/run/systemd/system/$dest"
done
systemd-analyze verify "/run/systemd/system/$capture" "/run/systemd/system/$admission"
systemctl daemon-reload
systemctl start "$capture"
socket="/run/$ingress_dir/hep.sock"
state="/var/lib/$state_dir"
pid=$(systemctl show "$capture" -p MainPID --value)
[[ -S $socket && $pid -gt 0 && ! /proc/"$pid"/ns/net -ef /proc/1/ns/net ]]
[[ $(stat -c '%u:%g:%a' "$socket") == "$(id -u postgres):$publisher_gid:660" ]]
printf 'RTPENGINE_UID=%s CAPTURE_UID=%s SHARED_GID=%s\n' "$publisher_uid" "$(id -u postgres)" "$publisher_gid"
mkdir proof/reinvite
timeout --kill-after=8s 100s unshare --net -- bash -ec '
  ip link set lo up
  export PATH=$2:$PATH LUMINOR_LAB_NETNS=1 LUMINOR_LAB_OPENSIPS_BIN=$2/opensips
  export LUMINOR_MEDIA_OBSERVATIONS=1 LUMINOR_MEDIA_TEST_RTCP_QUALITY=1 LUMINOR_MEDIA_TEST_NATIVE_RTCP_QUALITY=1
  export LUMINOR_MEDIA_TEST_RTCP_SOURCE_SWITCH=1 LUMINOR_MEDIA_TEST_RTCP_HEP=1 LUMINOR_MEDIA_TEST_RTCP_HEP_MONOLOGUES=1
  export LUMINOR_MEDIA_TEST_RTCP_HEP_RECEIPTS=1 LUMINOR_MEDIA_TEST_RTCP_WINDOW_JOURNAL=2 LUMINOR_MEDIA_TEST_RTCP_WINDOW_REINVITE=1
  export LUMINOR_MEDIA_TEST_RTCP_UNIX_SOCKET=$3 LUMINOR_MEDIA_TEST_RTCP_UNIX_QUEUE=$4
  exec bash lab/verify-p7-media-concurrent.sh "$1" "$2/modules"
' bash "$here/proof/reinvite" "$stage" "$socket" "$state" >proof/reinvite/run.log 2>&1 || { tail -n 28 proof/reinvite/run.log; exit 1; }
cat proof/reinvite/windows.log

python3 - "$socket" proof/reinvite/windows.hex <<'PYTHON'
import socket
import sys
from pathlib import Path
with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender:
    sender.sendto(bytes.fromhex(Path(sys.argv[2]).read_text().splitlines()[0]), sys.argv[1])
PYTHON
sleep .25
systemctl stop "$capture"
wait_capture_log 'durable_submissions=28 wrong_source=1'
[[ $(find "$state" -maxdepth 1 -type f -name '*.cdr' | wc -l) == 28 ]]
tar -C "$state" -czf proof/capture-queue.tar.gz .
(cd proof/reinvite && sha256sum call.pcap windows.w2 windows.hex)
sha256sum proof/capture-queue.tar.gz

install -d -m 0700 -o postgres -g postgres "$stage/db" "$stage/db-socket" "$stage/fixture"
for fact in windows.w2 journal routing; do
    install -m 0600 -o postgres -g postgres "proof/reinvite/$fact" "$stage/fixture/$fact"
done
runuser -u postgres -- "$pg/initdb" -D "$stage/db" -A peer --no-instructions >/dev/null
unshare --net -- runuser -u postgres -- "$pg/pg_ctl" -D "$stage/db" -l "$stage/db/pg.log" \
    -o "-c listen_addresses='' -c unix_socket_directories=$stage/db-socket -c cluster_name=luminor-cdr-proof -c shared_buffers=16MB -c max_connections=20" \
    -w -t 20 start >/dev/null
pg_ready=1
sql() { runuser -u postgres -- "$pg/psql" -h "$stage/db-socket" -U postgres -XqAt -v ON_ERROR_STOP=1 "$@"; }
sql -c 'CREATE SCHEMA luminor; CREATE ROLE luminor_cdr_writer NOLOGIN; GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer;'
for migration in database/migrations/*.sql; do
    sed '/^-- +goose Down/,$d' "$migration" | sql
done
sql -c 'GRANT SELECT ON luminor.cdr_milestone TO luminor_cdr_writer;'
(
    cd internal/cdrspool
    runuser -u postgres -- env "LUMINOR_LAB_CDR_PG_SOCKET=$stage/db-socket" "LUMINOR_LAB_RTCP_SYSTEMD_FIXTURE=$stage/fixture" \
        "$stage/cdrspool.test" -test.run '^TestPostgresRTCPUnixSystemdSeed$' -test.v
)
printf "host=%s dbname=postgres user=postgres sslmode=disable options='-c role=luminor_cdr_writer'\n" "$stage/db-socket" >"$stage/dsn"
systemctl start "$admission"
pid=$(systemctl show "$admission" -p MainPID --value)
[[ $pid -gt 0 && ! /proc/"$pid"/ns/net -ef /proc/1/ns/net ]]
systemctl start "$capture"
for _ in {1..50}; do
    stored=$(sql -c 'SELECT count(*) FROM luminor.call_media_rtcp_observation')
    pending=$(find "$state" -maxdepth 1 -type f -name '*.cdr' | wc -l)
    if [[ $stored == 20 && $pending == 0 ]]; then break; fi
    sleep .2
done
[[ $stored == 20 && $pending == 0 ]]
[[ $(sql -c 'SELECT count(*) FROM luminor.call_media_rtcp_observation WHERE attempt<>2') == 0 ]]
systemctl stop "$capture"
wait_capture_log 'accepted=20 .*rejected=8 .*pending=0'
printf 'UNIX_AUTHENTICATED_REPORTS=28 SYSTEMD_REPLAY_ACCEPTED=20 REJECTED_PENDING_EPOCH=8\n'
