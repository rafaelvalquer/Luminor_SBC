#!/usr/bin/env bash
# Verify a restored guest only after an ungraceful shutdown and reboot.
set -euo pipefail
umask 077
input=${1:?fixture directory}
evidence=${2:?output directory}
cut=${3:?cut point}
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
[[ $cut == baseline || $cut == preparation || $cut == publication || $cut == media-publication ||
   $cut == media-rollback || $cut == commit ]]
lab=$(dirname -- "$0")
root=/etc/luminor/sbc
journal=/mnt/proof-journal
archive=/mnt/proof-archive
backup=/mnt/proof-backup
spool=luminor-sbc-cdr-spool.service
mkdir -p "$evidence"
mount /dev/vdc "$journal"
mount /dev/vdd "$archive"
mount -o ro /dev/vde "$backup"
source "$lab/restore-unified-clean-debian.sh"
systemctl start postgresql@17-main.service

# Verify a W2 or dual manifest without changing the restored guest or starting replay.
verify_w2() {
    local baseline=/var/lib/p8-w2-proof-before
    local digest=$1 snapshot=$2 unit guards residue boot_id
    boot_id=$(cat /proc/sys/kernel/random/boot_id)
    local queues=(/var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing
                  /var/lib/luminor-cdr-rtcp-window /var/lib/luminor-rtcp-capture)

    w2_state() {
        python3 -B - "$lab" "$snapshot" "$digest" "$journal" "$archive" "$1" "${P8_W2_SNAPSHOT_SCOPE:-backlog}" <<'PY'
import hashlib
import grp
import json
from pathlib import Path
import pwd
import runpy
import stat
import subprocess
import sys

lab, source, digest, journal, archive, action, scope = sys.argv[1:]
source, journal, archive = Path(source), Path(journal), Path(archive)
if not source.stat().st_dev == source.parent.stat().st_dev:
    raise RuntimeError("snapshot does not belong to the backup mount")
restore = runpy.run_path(str(Path(lab) / "restore-unified-observability.py"))
capture = restore["CAPTURE"]
tools = runpy.run_path(capture["MAINTENANCE"])
config = tools["settings"](tools["BASE"] / "observability-compiler.env")
capture_id = capture["w2_capture_id"](config, tools)
if capture_id is None:
    raise RuntimeError("the verifier requires a provisioned W2 profile")
media_pair = capture["selected_media_pair"]()
expected_counts, _ = restore["snapshot_manifest"](source, digest, config[capture["NODE_KEY"]], capture_id,
                                                  media_pair=media_pair)
tables = capture["count_tables"](capture_id)
query = "SELECT " + ", ".join(f"(SELECT count(*) FROM luminor.{table})" for table in tables)
counts = [int(value) for value in restore["db"](
    "pg", "-c", query, check=True, stdout=subprocess.PIPE).stdout.strip().split("|")]

streams = capture["snapshot_streams"](capture_id)
queues = {name: tools["STATES"][name] for name in streams}
queues["rtcp-capture"] = capture["W2_CAPTURE_QUEUE"]
expected_journals = {journal / name / "events.log": source / f"{name}.journal" for name in streams}
journal_acl = (pwd.getpwnam("opensips").pw_uid, grp.getgrnam("luminor-sbc-evi").gr_gid, 0o640)
spool_uid = pwd.getpwnam("luminor_cdr_writer").pw_uid
if scope == "backlog":
    if not list((source / "archive/rtcp-window").glob("*.r1")):
        raise RuntimeError("fixture must contain a W2 cold archive payload")
    for name in ("rtcp-window", "rtcp-capture"):
        if not list((source / "queues" / name).glob("*.cdr")):
            raise RuntimeError(f"fixture must contain pending entries in {name}")
    if not (source / "rtcp-window.source-cursor.json").is_file():
        raise RuntimeError("fixture must contain the forensic W2 cursor")
elif scope != "inventory":
    raise RuntimeError("invalid W2 snapshot scope")

def signature(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise RuntimeError(f"invalid file in recovery proof: {path}")
    with path.open("rb") as handle:
        return [info.st_ino, info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode),
                info.st_size, hashlib.file_digest(handle, "sha256").hexdigest()]

def inventory(folder):
    return {p.name: signature(p) for p in sorted(folder.iterdir())
            if not p.name.startswith(".restore-") and p.name != "lost+found"}

def check_payload(destination, info, reference, acl):
    if info[4:] != signature(reference)[4:]:
        raise RuntimeError(f"restored bytes differ: {destination}")
    if tuple(info[1:4]) != acl:
        raise RuntimeError(f"restored ownership or mode differs: {destination}")

state = {"counts": counts, "journals": {}, "archives": {}, "queues": {}, "alpha": {}}
for destination, reference in expected_journals.items():
    state["journals"][str(destination)] = signature(destination)
    if action == "committed":
        check_payload(destination, state["journals"][str(destination)], reference, journal_acl)
for section, directories in (("archive", {name: archive / name for name in streams}),
                             ("queues", queues)):
    for name, destination in directories.items():
        inventory_now = inventory(destination)
        state[section if section == "queues" else "archives"][name] = inventory_now
        if action == "committed":
            references = inventory(source / section / name)
            if inventory_now.keys() != references.keys():
                raise RuntimeError(f"restored inventory differs: {destination}")
            for entry, info in inventory_now.items():
                gid = destination.stat().st_gid
                if section == "queues":
                    acl = (spool_uid, gid, 0o600)
                elif entry.endswith(".recovery.json"):
                    acl = (0, 0, 0o644)
                else:
                    acl = (0, gid, 0o600)
                check_payload(destination / entry, info, source / section / name / entry, acl)
if (source / "alpha").is_dir():
    for name, (destination, mode) in capture["alpha_files"](media_pair).items():
        state["alpha"][name] = signature(destination)
        if action == "committed":
            check_payload(destination, state["alpha"][name], source / "alpha" / name, (0, 0, mode))

if action == "baseline":
    if any(counts) or any(info[4] for info in state["journals"].values()) \
            or any(state["archives"].values()) or any(state["queues"].values()):
        raise RuntimeError("W2 baseline requires an empty, stopped restore target")
elif action == "committed" and counts != expected_counts:
    raise RuntimeError("committed PostgreSQL counts do not match the trusted snapshot")
print(json.dumps(state, sort_keys=True))
PY
    }

    if [[ $cut == baseline ]]; then
        [[ ! -e $root/observability-restore.pending && ! -e $baseline && ! -e $baseline.boot-id ]]
        systemctl is-active --quiet "$spool" && exit 1
        w2_state baseline >"$evidence/baseline.json"
        install -m 0600 "$evidence/baseline.json" "$baseline"
        printf '%s\n' "$boot_id" >"$baseline.boot-id"
        sync -f "$baseline"
        return
    fi
    if [[ $cut == media-publication || $cut == media-rollback ]]; then
        [[ -f $snapshot/alpha/rtpengine-standard.conf ]]
    fi
    [[ -s $root/observability-restore.pending && -s $baseline ]]
    [[ -s $baseline.boot-id && $(<"$baseline.boot-id") != "$boot_id" ]]
    cp -- "$baseline.boot-id" "$evidence/previous-boot-id"
    printf '%s\n' "$boot_id" >"$evidence/recovery-boot-id"
    guards=$(python3 -B - "$lab/observability-restore-recovery.py" "$snapshot" <<'PY'
import runpy
from pathlib import Path
import sys

recovery = runpy.run_path(sys.argv[1])
units = (*recovery["UNITS"], *recovery["W2_UNITS"])
if (Path(sys.argv[2]) / "alpha/rtpengine-standard.conf").is_file():
    units += (recovery["STANDARD_UNIT"],)
print("\n".join(units))
PY
    )
    while IFS= read -r unit; do
        systemctl start "$unit" || :
        [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
        [[ $(systemctl show -p ConditionResult --value "$unit") == no ]]
        [[ $(systemctl show -p DropInPaths --value "$unit") == *zz-observability-restore.conf* ]]
        printf '%s condition=no\n' "$unit"
    done <<<"$guards" >"$evidence/guards.txt"

    w2_state observe >"$evidence/pre-recovery.json"
    if [[ $cut == preparation ]]; then
        cmp "$baseline" "$evidence/pre-recovery.json"
        [[ $(find "$journal/cdr" -maxdepth 1 -type f -name '.restore-*' -printf '%s\n') == 1 ]]
    elif cmp -s "$baseline" "$evidence/pre-recovery.json"; then
        printf 'cut did not interrupt a published file\n' >&2
        exit 1
    fi
    if [[ $cut == media-publication || $cut == media-rollback ]]; then
        python3 -B - "$baseline" "$evidence/pre-recovery.json" "$cut" <<'PY'
import json
from pathlib import Path
import sys

before, interrupted = [json.loads(Path(path).read_text())["alpha"] for path in sys.argv[1:3]]
published = {name for name in ("opensips.cfg", "rtpengine.conf", "rtpengine-standard.conf")
             if before[name] != interrupted[name]}
expected = {"opensips.cfg", "rtpengine.conf"} if sys.argv[3] == "media-publication" else {"opensips.cfg"}
if published != expected:
    raise RuntimeError(f"wrong publication boundary: {sorted(published)}")
PY
    fi
    python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/recovery.txt"
    [[ ! -e $root/observability-restore.pending ]]
    if [[ $cut == commit ]]; then
        grep -Fxq 'Recovered committed restore' "$evidence/recovery.txt"
        w2_state committed >"$evidence/post-recovery.json"
    else
        if [[ $cut == preparation ]]; then
            grep -Fxq 'Discarded interrupted restore preparation' "$evidence/recovery.txt"
        else
            grep -Fxq 'Rolled back interrupted restore' "$evidence/recovery.txt"
        fi
        w2_state baseline >"$evidence/post-recovery.json"
        cmp "$baseline" "$evidence/post-recovery.json"
    fi
    python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/repeat.txt"
    grep -Fxq 'No pending observability restore' "$evidence/repeat.txt"
    w2_state observe | cmp "$evidence/post-recovery.json" -
    residue=$(find "$journal" "$archive" "$root" "${queues[@]}" \( -name '.restore-*' -o -name '.p8-seal-*' \) -print -quit)
    [[ -z $residue ]]
    printf 'P8 W2 CRASH RECOVERY %s PASS\n' "$cut" | tee "$evidence/status.txt"
}

if [[ ${4:-} ]]; then
    [[ $4 =~ ^[0-9a-f]{64}$ ]]
    verify_w2 "$4" "$backup/complete"
    exit
fi
[[ $cut != baseline ]]
[[ -s $root/observability-restore.pending ]]
for unit in luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service \
    luminor-sbc-signaling.service "$spool" luminor-sbc-sip-trace.service \
    luminor-sbc-cdr-archive-retention.timer luminor-sbc-routing-archive-retention.timer; do
    systemctl start "$unit" || :
    [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
    [[ $(systemctl show -p ConditionResult --value "$unit") == no ]]
    printf '%s condition=no\n' "$unit"
done >"$evidence/guards.txt"
state() {
    for path in "$journal/"{cdr,routing}/events.log \
        "$root/"{opensips.cfg,rtpengine.conf,observability-compiler.env,alpha/totp-key,alpha/initial-admin-password}; do
        stat -c '%i:%a' "$path"
        sha256sum <"$path"
    done
}
state >"$evidence/pre-recovery.txt"
if [[ $cut == preparation ]]; then
    cmp /var/lib/p8-proof-before "$evidence/pre-recovery.txt"
    [[ $(find "$journal/cdr" -maxdepth 1 -type f -name '.restore-*' -printf '%s\n') == 1 ]]
elif cmp -s /var/lib/p8-proof-before "$evidence/pre-recovery.txt"; then
    printf 'cut did not interrupt a published file\n' >&2
    exit 1
fi
python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/recovery.txt"
[[ ! -e $root/observability-restore.pending ]]
[[ $(systemctl show -p ActiveState --value "$spool") == inactive ]]
if [[ $cut != commit ]]; then
    if [[ $cut == preparation ]]; then
        grep -Fxq 'Discarded interrupted restore preparation' "$evidence/recovery.txt"
    else
        grep -Fxq 'Rolled back interrupted restore' "$evidence/recovery.txt"
    fi
    state | cmp /var/lib/p8-proof-before -
    [[ $(pg -c "$counts_sql") == '0|0|0' ]]
else
    grep -Fxq 'Recovered committed restore' "$evidence/recovery.txt"
    for stream in cdr routing; do
        cmp "$journal/$stream/events.log" "$backup/complete/$stream.journal"
    done
    for name in opensips.cfg rtpengine.conf observability-compiler.env; do
        cmp "$root/$name" "$backup/complete/alpha/$name"
    done
    for name in totp-key initial-admin-password; do
        cmp "$root/alpha/$name" "$backup/complete/alpha/$name"
    done
    [[ $(pg -c "$counts_sql") == '1|5|10' ]]
fi
state >"$evidence/post-recovery.txt"
python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/repeat.txt"
grep -Fxq 'No pending observability restore' "$evidence/repeat.txt"
state | cmp "$evidence/post-recovery.txt" -
[[ -z $(find "$journal" "$archive" "$root" /var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing -name '.restore-*' -print -quit) ]]
if [[ $cut == commit ]]; then
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    tar -xzf "$input/alpha.tar.gz" -C "$work"
    bash "$input/install-alpha-console.sh" "$(cat "$work/COMMIT")" "$work" >"$evidence/alpha.log" 2>&1
    seed=$(sed -n 's/^LUMINOR_OBSERVABILITY_GENERATION=//p' "$root/observability-compiler.env")
    bash "$input/install-telemetry.sh" unified-node '192.168.56.20:5060,127.0.0.1:15060' 1 "$journal" "$seed" \
        >"$evidence/telemetry.log" 2>&1
    for _ in {1..45}; do
        if curl -fsS --max-time 1 -o /dev/null http://127.0.0.1:8080/ 2>/dev/null; then break; fi
        sleep .2
    done
    curl -fsS --max-time 2 -o /dev/null http://127.0.0.1:8080/
    systemctl is-active --quiet "$spool"
    [[ $(pg -c "$counts_sql") == '1|5|10' ]]
    [[ $(pg -c 'SELECT count(*) FROM luminor.call_routing_attempt') == 1 ]]
    [[ -z $(find /var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing -name '*.cdr' -print -quit) ]]
    printf 'Alpha HTTP 200, CDR and Routing Trace unchanged\n' >"$evidence/services.txt"
fi
printf 'P8 CRASH RECOVERY %s PASS\n' "$cut" | tee "$evidence/status.txt"
