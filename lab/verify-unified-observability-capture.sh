#!/usr/bin/env bash
# Validate the P8 snapshot against packaged Debian units and real durable spool files.
set -euo pipefail
umask 077
input=${1:?package fixtures}
evidence=${2:?evidence directory}
capture=${3:?capture or restore helper}
restore_digest=${4:-}
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
root=/etc/luminor/sbc
journal=/mnt/proof-journal
archive=/mnt/proof-archive
backup=/mnt/proof-backup
spool=luminor-sbc-cdr-spool.service
signaling=luminor-sbc-signaling.service
writer=/run/lock/luminor-sbc-journal-writer.lock
deploy=$root/opensips.cfg.deployment-lock
cdr_queue=/var/lib/luminor-cdr-spool
routing_queue=/var/lib/luminor-cdr-routing
mkdir -p "$evidence"
trap 'journalctl --no-pager -u postgresql@17-main.service -u "$spool" >"$evidence/systemd.log" || :' EXIT
(cd "$input" && sha256sum --check --strict SHA256SUMS) >"$evidence/packages.log"
dpkg -i "$input/modules.deb" "$input/rtpengine.deb" "$input/config.deb" >>"$evidence/packages.log" 2>&1
[[ -z $(dpkg --audit) ]]
for path in "$root" "$journal" "$archive" "$backup"; do install -d -m 0755 "$path"; done
mount /dev/vdc "$journal"
mount /dev/vdd "$archive"
if [[ $restore_digest ]]; then
    mount -o ro /dev/vde "$backup"
else
    mount /dev/vde "$backup"
fi
getent group luminor-sbc-evi >/dev/null || groupadd --system luminor-sbc-evi
id luminor_cdr_writer >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin luminor_cdr_writer
for stream in cdr routing; do
    install -d -m 0750 -o opensips -g luminor-sbc-evi "$journal/$stream"
    install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$journal/$stream/events.log"
    install -d -m 0700 "$archive/$stream"
done
printf 'LUMINOR_OBSERVABILITY_NODE=fixture-node\nLUMINOR_OBSERVABILITY_CDR_JOURNAL=%s/cdr/events.log\nLUMINOR_OBSERVABILITY_ROUTING_JOURNAL=%s/routing/events.log\n' \
    "$journal" "$journal" >"$root/observability-compiler.env"
install -m 0640 -o root -g opensips /dev/null "$writer"
install -m 0600 /dev/null "$deploy"
install -d "/run/systemd/system/$signaling.d"
printf '[Service]\nKillMode=control-group\nEnvironment=LUMINOR_OBSERVABILITY_WRITER_LOCK=%s\n' "$writer" \
    >"/run/systemd/system/$signaling.d/capture-proof.conf"
endpoint=/run/nonexistent-p8-socket
[[ ! $restore_digest ]] || endpoint=/var/run/postgresql
printf 'host=%s dbname=luminor_alpha user=luminor_cdr_writer sslmode=disable\n' "$endpoint" >"$root/proof-dsn"
chown luminor_cdr_writer "$root/proof-dsn"
cat >"/run/systemd/system/$spool" <<UNIT
[Service]
Type=exec
User=luminor_cdr_writer
SupplementaryGroups=luminor-sbc-evi
StateDirectory=luminor-cdr-spool luminor-cdr-routing
StateDirectoryMode=0700
RuntimeDirectory=luminor-cdr-admission luminor-sbc-evi
RuntimeDirectoryMode=0700
ExecStart=$input/luminor-cdr-spool --db-url-file $root/proof-dsn --node fixture-node --state-dir $cdr_queue --admission-socket /run/luminor-cdr-admission/events.sock --evi-socket /run/luminor-sbc-evi/evi.sock --evi-uid $(id -u opensips) --evi-gid $(getent group luminor-sbc-evi | cut -d: -f3) --evi-journal $journal/cdr/events.log --routing-journal $journal/routing/events.log --routing-state-dir $routing_queue
UNIT
for unit in luminor-sbc-api luminor-sbc-agent luminor-sbc-sip-trace; do
    install -m 0644 "$input/units/$unit.service" "/run/systemd/system/$unit.service"
done
if [[ ! -f /etc/postgresql/17/main/postgresql.conf ]]; then
    pg_createcluster --start-conf=manual 17 main >"$evidence/postgresql-init.log" 2>&1
fi
install -d -m 0755 /etc/postgresql/17/main/conf.d
printf "listen_addresses = ''\n" >/etc/postgresql/17/main/conf.d/p8-offline.conf
chmod 0644 /etc/postgresql/17/main/conf.d/p8-offline.conf
systemctl daemon-reload
systemctl restart postgresql@17-main.service
runuser -u postgres -- createdb luminor_alpha
runuser -u postgres -- "$input/goose" -dir "$input/migrations" postgres \
    'host=/var/run/postgresql dbname=luminor_alpha sslmode=disable' up >"$evidence/migrations.log" 2>&1
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
if [[ $restore_digest ]]; then
    bash "$(dirname -- "$capture")/verify-unified-observability-restore.sh" \
        "$evidence" "$backup/complete" "$restore_digest" "$capture"
    exit
fi
pg -c "INSERT INTO luminor.commercial_session VALUES ('fixture-node',repeat('b',32),repeat('a',64))"
python3 - "$journal" "$archive" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

journal, archive = map(Path, sys.argv[1:])
event = "fixture-node|" + "b" * 32 + "|" + "c" * 64
rows = {
    "cdr": event + "|opensips|0|cdr.started|1|1728000000|0|0|-|0\n",
    "routing": "r1|" + event + "|1|1728000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0\n",
}
for stream, row in rows.items():
    (journal / stream / "events.log").write_text(row, encoding="ascii")
    fingerprint = "d" * 32
    suffix = ".cdr" if stream == "cdr" else ".r1"
    payload = ("previous " + stream + "\n").encode("ascii")
    folder = archive / stream
    (folder / (fingerprint + suffix)).write_bytes(payload)
    (folder / (fingerprint + ".json")).write_text(json.dumps({
        "rotation": {"id": fingerprint},
        "payload_suffix": suffix,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "archived_at_ns": 1728000000000000000,
    }), encoding="ascii")
    # A legacy expiration without a remaining payload predates receipt retention.
    (folder / ("e" * 32 + ".expired.json")).write_text(json.dumps({
        "rotation": {"id": "e" * 32},
        "payload_suffix": suffix,
        "bytes": 0,
        "sha256": hashlib.sha256(b"").hexdigest(),
        "archived_at_ns": 1728000000000000000,
    }), encoding="ascii")
PY
systemctl start "$spool"
queue_ready() {
    [[ -n $(find "$cdr_queue" -name '*.cdr' -print -quit) && -s $cdr_queue/.evi-journal-cursor &&
       -n $(find "$routing_queue" -name '*.cdr' -print -quit) && -s $routing_queue/.evi-journal-cursor ]]
}
for _ in {1..60}; do
    queue_ready && break
    sleep .2
done
queue_ready
systemctl stop "$spool"

snapshot() {
    find "$journal" "$archive" "$cdr_queue" "$routing_queue" -type f -print0 \
        | sort -z | xargs -0 sha256sum
}
snapshot >"$evidence/source-before.sha256"
reject() {
    local label=$1
    shift
    if "$@" >"$evidence/$label.log" 2>&1; then
        printf 'unexpected success: %s\n' "$label" >&2
        exit 1
    fi
    [[ ! -e $backup/$label ]]
    [[ -z $(find "$backup" -maxdepth 1 -name '.capture-*' -print -quit) ]]
}
for entry in "deploy:$deploy" "writer:$writer" "cdr-queue:$cdr_queue" "routing-queue:$routing_queue"; do
    label=${entry%%:*}
    reject "$label" flock "${entry#*:}" python3 -B "$capture" "$archive" "$backup/$label"
    grep -Fq 'Resource temporarily unavailable' "$evidence/$label.log"
done
touch "$journal/cdr/events.log.pending"
reject pending python3 -B "$capture" "$archive" "$backup/pending"
grep -Fq 'resolve active cdr rotation' "$evidence/pending.log"
rm "$journal/cdr/events.log.pending"
touch "$journal/cdr.recovery.json"
reject recovery python3 -B "$capture" "$archive" "$backup/recovery"
grep -Fq 'resolve active CDR recovery' "$evidence/recovery.log"
rm "$journal/cdr.recovery.json"
ln -s "$archive/cdr/$(printf 'd%.0s' {1..32}).cdr" "$archive/cdr/$(printf 'a%.0s' {1..32}).cdr"
reject cold-link python3 -B "$capture" "$archive" "$backup/cold-link"
grep -Fq 'orphaned payload' "$evidence/cold-link.log"
rm "$archive/cdr/$(printf 'a%.0s' {1..32}).cdr"
pg -c 'ALTER TABLE luminor.call_routing_attempt RENAME TO fail_capture'
reject incomplete python3 -B "$capture" "$archive" "$backup/incomplete"
grep -Fq 'call_routing_attempt' "$evidence/incomplete.log"
pg -c 'ALTER TABLE luminor.fail_capture RENAME TO call_routing_attempt'
python3 -B "$capture" "$archive" "$backup/complete"
snapshot | cmp "$evidence/source-before.sha256" -
python3 - "$backup/complete" <<'PY'
import hashlib
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
manifest = json.loads((root / "manifest.json").read_text())
assert manifest["format"] == 1 and manifest["node"] == "fixture-node"
assert manifest["counts"] == [1, 0, 0, 0]
files = {f.relative_to(root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
         for f in root.rglob("*") if f.is_file() and f.name != "manifest.json"}
assert files == manifest["files"] and len(files) == 13, files.keys()
for stream in ("cdr", "routing"):
    assert len(list((root / "queues" / stream).glob("*.cdr"))) == 1
    assert (root / (stream + ".source-cursor.json")).is_file()
PY
cp "$backup/complete/manifest.json" "$evidence/manifest.json"
printf 'P8 UNIFIED OBSERVABILITY CAPTURE PASS\n' | tee "$evidence/status.txt"
