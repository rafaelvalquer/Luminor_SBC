#!/usr/bin/env bash
# Validate the installed retention timer with synthetic archives in a disposable QEMU guest.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if (($# != 2 || EUID != 0)) ||
    [[ $(systemd-detect-virt --vm) != qemu || $(ps -p 1 -o comm=) != systemd ||
       $(ip -o link show | wc -l) != 1 || -n $(ip -4 route show table all default) ||
       -n $(ip -6 route show table all default) ]]; then
    echo 'Usage on a disposable Debian QEMU guest without a NIC: verify-p7-routing-archive-retention.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]

input=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
base=/etc/luminor/sbc
journal_root=/mnt/proof-journal
archive_root=/mnt/proof-archive
journal=$journal_root/routing/events.log
routing=$archive_root/routing
policy=$base/routing-archive-retention.json
deploy_lock=$base/opensips.cfg.deployment-lock
rotation_lock=$journal.rotation.lock
timer=luminor-sbc-routing-archive-retention.timer
service=luminor-sbc-routing-archive-retention.service
sip=luminor-sbc-signaling.service
media=luminor-sbc-media.service
spool=luminor-sbc-cdr-spool.service
units=("$sip" "$media" "$spool" postgresql@17-main.service)

[[ ! -e $base && ! -e $journal_root && ! -e $archive_root ]]
mkdir -- "$out"
trap 'journalctl --no-pager -u "$service" -u "$timer" -u "$sip" -u "$media" -u "$spool" >"$out/systemd.log" || true' EXIT

(
    cd -- "$input"
    sha256sum --check --strict SHA256SUMS
)
dpkg -i "$input/modules.deb" "$input/rtpengine.deb" "$input/config.deb" >"$out/install.log" 2>&1
[[ -z $(dpkg --audit) ]]
systemctl daemon-reload
[[ $(systemctl is-enabled "$timer" 2>/dev/null || true) == disabled ]]
[[ $(systemctl show "$timer" -p ActiveState --value) == inactive ]]
install -d -m 0755 "$base" "$journal_root" "$archive_root"
for dev in /dev/vdc /dev/vdd; do
    for _ in {1..50}; do [[ -b $dev ]] && break; sleep .2; done
done
mount /dev/vdc "$journal_root"
mount /dev/vdd "$archive_root"
[[ $(findmnt -n -o FSTYPE --mountpoint "$journal_root") == ext4 ]]
[[ $(findmnt -n -o FSTYPE --mountpoint "$archive_root") == ext4 ]]
[[ $(stat -c %d /) != "$(stat -c %d "$journal_root")" &&
   $(stat -c %d /) != "$(stat -c %d "$archive_root")" &&
   $(stat -c %d "$journal_root") != "$(stat -c %d "$archive_root")" ]]
findmnt -n -o SOURCE,FSTYPE,TARGET --mountpoint "$journal_root" >"$out/mounts.txt"
findmnt -n -o SOURCE,FSTYPE,TARGET --mountpoint "$archive_root" >>"$out/mounts.txt"

getent group luminor-sbc-evi >/dev/null || groupadd --system luminor-sbc-evi
id luminor_cdr_writer >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin luminor_cdr_writer
for stream in cdr routing; do
    install -d -m 0750 -o opensips -g luminor-sbc-evi "$journal_root/$stream"
    install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$journal_root/$stream/events.log"
    install -d -m 0700 "$archive_root/$stream"
done
printf 'LUMINOR_OBSERVABILITY_NODE=proof-node\nLUMINOR_OBSERVABILITY_CDR_JOURNAL=%s/cdr/events.log\nLUMINOR_OBSERVABILITY_ROUTING_JOURNAL=%s/routing/events.log\n' \
    "$journal_root" "$journal_root" >"$base/observability-compiler.env"

expire_id=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
fresh_id=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
active_id=cccccccccccccccccccccccccccccccc
resume_id=dddddddddddddddddddddddddddddddd
legacy_id=eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee
cdr_id=ffffffffffffffffffffffffffffffff
python3 - "$archive_root" "$journal" "$expire_id" "$fresh_id" "$active_id" "$resume_id" "$legacy_id" "$cdr_id" <<'PY'
from pathlib import Path
import hashlib
import json
import sys
import time

root, journal = map(Path, sys.argv[1:3])
expired, fresh, active, resume, legacy, cdr = sys.argv[3:]
now = time.time_ns()
old = now - 7200_000_000_000
for ident, age, folder, suffix, tombstone in (
    (expired, old, "routing", ".r1", False),
    (fresh, now, "routing", ".r1", False),
    (active, old, "routing", ".r1", False),
    (resume, old, "routing", ".r1", True),
    (legacy, None, "routing", ".r1", False),
    (cdr, old, "routing", ".cdr", False),
    (cdr, old, "cdr", ".cdr", False),
):
    data = b"synthetic archive fixture\n"
    (root / folder / (ident + suffix)).write_bytes(data)
    receipt = {"rotation": {"id": ident}, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    if age is not None:
        receipt["archived_at_ns"] = age
    if suffix != ".r1":
        receipt["payload_suffix"] = suffix
    (root / folder / (ident + (".expired.json" if tombstone else ".json"))).write_text(json.dumps(receipt))
journal.with_name(journal.name + ".rotation.json").write_text(json.dumps({"id": active}))
PY

systemctl start "$service"
[[ $(systemctl show "$service" -p ConditionResult --value) == no ]]
[[ -f $routing/$expire_id.r1 ]]
printf '%s\n' absent-policy-skipped >"$out/negative-controls.txt"

ip link set lo up
for address in 10 20 30; do ip addr add "192.168.56.$address/32" dev lo; done
install -m 0644 /usr/share/luminor/sbc/examples/{opensips.cfg,rtpengine.conf} "$base/"
systemctl start "$sip"
for _ in {1..60}; do
    if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    sleep .2
done
ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'

systemctl start postgresql@17-main.service
runuser -u postgres -- createdb luminor_retention_proof
runuser -u postgres -- "$input/goose" -dir "$input/migrations" postgres \
    'host=/var/run/postgresql dbname=luminor_retention_proof sslmode=disable' up >"$out/migrations.log" 2>&1
runuser -u postgres -- psql -Xq -v ON_ERROR_STOP=1 -d luminor_retention_proof <<'SQL'
CREATE ROLE luminor_cdr_writer LOGIN;
GRANT CONNECT ON DATABASE luminor_retention_proof TO luminor_cdr_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.cdr_event,luminor.commercial_session,luminor.cdr_milestone,luminor.call_routing_attempt TO luminor_cdr_writer;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO luminor_cdr_writer;
SQL
printf 'host=/var/run/postgresql dbname=luminor_retention_proof user=luminor_cdr_writer sslmode=disable\n' >"$base/proof-spool-dsn"
chown luminor_cdr_writer "$base/proof-spool-dsn"
cat >"/run/systemd/system/$spool" <<UNIT
[Service]
Type=exec
User=luminor_cdr_writer
SupplementaryGroups=luminor-sbc-evi
StateDirectory=luminor-cdr-spool luminor-cdr-routing
StateDirectoryMode=0700
RuntimeDirectory=luminor-cdr-admission luminor-sbc-evi luminor-cdr-metrics
RuntimeDirectoryMode=0700
ExecStart=$input/luminor-cdr-spool --db-url-file $base/proof-spool-dsn --node proof-node --state-dir /var/lib/luminor-cdr-spool --admission-socket /run/luminor-cdr-admission/events.sock --evi-socket /run/luminor-sbc-evi/evi.sock --evi-uid $(id -u opensips) --evi-gid $(getent group luminor-sbc-evi | cut -d: -f3) --evi-journal $journal_root/cdr/events.log --routing-journal $journal --routing-state-dir /var/lib/luminor-cdr-routing --metrics-socket /run/luminor-cdr-metrics/metrics.sock
UNIT
systemctl daemon-reload
systemctl start "$spool"
for _ in {1..50}; do
    [[ -S /run/luminor-cdr-metrics/metrics.sock ]] && break
    sleep .2
done
[[ -S /run/luminor-cdr-metrics/metrics.sock ]]

snapshot() {
    for unit in "${units[@]}"; do systemctl is-active --quiet "$unit"; done
    systemctl show -p Id,ActiveState,MainPID,InvocationID "${units[@]}"
    ip -o link show | sed -E 's/UP,LOWER_UP/UP,LOWER_UP/'
    ip -o addr show
    ip -4 route show table all
    ip -6 route show table all
    ss -H -lntu | sort
}
snapshot >"$out/before.txt"
sha256sum "$routing/"{b*,c*,e*,f*} "$archive_root/cdr/"* "$journal" "$journal.rotation.json" \
    "$journal_root/cdr/events.log" "$base/"{opensips.cfg,rtpengine.conf} >"$out/protected.sha256"

set_policy() {
    printf '{"archive_root":"%s","max_age_seconds":3600}\n' "$1" >"$policy"
}
rejected() {
    local label=$1 pattern=$2
    if systemctl start "$service" >"$out/$label-start.log" 2>&1; then
        echo "Unexpected success: $label" >&2
        return 1
    fi
    journalctl -u "$service" -n 14 --no-pager >"$out/$label-journal.log"
    grep -Fq "$pattern" "$out/$label-journal.log"
    [[ -f $routing/$expire_id.r1 && ! -e $routing/$expire_id.expired.json ]]
    systemctl reset-failed "$service"
    printf '%s\n' "$label" >>"$out/negative-controls.txt"
}

set_policy "$out"
rejected wrong-mount 'expected a separate root-owned mount'
set_policy "$journal_root"
rejected same-mount 'archives must use a different dedicated mount'
set_policy "$archive_root"
for lock in "$deploy_lock" "$rotation_lock"; do
    (
        umask 077
        flock -n -x 9
        rejected "busy-${lock##*/}" 'Resource temporarily unavailable'
    ) 9>>"$lock"
done

install -d -m 0755 "/run/systemd/system/$timer.d"
cat >"/run/systemd/system/$timer.d/01-fixture-schedule.conf" <<'UNIT'
[Timer]
OnCalendar=
OnActiveSec=2s
RandomizedDelaySec=0
AccuracySec=10ms
UNIT
systemctl daemon-reload
systemctl start "$timer"
for _ in {1..70}; do
    if [[ -f $routing/$expire_id.expired.json && ! -e $routing/$resume_id.r1 ]]; then break; fi
    sleep .2
done
[[ -n $(systemctl show "$timer" -p LastTriggerUSec --value) &&
   $(systemctl show "$service" -p Result --value) == success ]]
systemctl show "$timer" -p LastTriggerUSec >"$out/timer-trigger.txt"
journalctl -u "$service" -n 18 --no-pager >"$out/sweep-journal.log"
grep -Fq "\"expired\": [\"$expire_id\", \"$resume_id\"]" "$out/sweep-journal.log"
[[ -f $routing/$expire_id.expired.json && ! -e $routing/$expire_id.r1 &&
   ! -e $routing/$expire_id.json && -f $routing/$resume_id.expired.json && ! -e $routing/$resume_id.r1 ]]

systemctl start "$service"
journalctl -u "$service" -n 10 --no-pager | grep -F '"expired": []' >"$out/idempotent.log"
sha256sum --check --strict "$out/protected.sha256" >"$out/protected-check.log"
snapshot | cmp "$out/before.txt" -
printf '%s\n' 'P7 ROUTING ARCHIVE RETENTION SYSTEMD PASS' | tee "$out/status.txt"
