#!/usr/bin/env bash
# Validate opt-in CDR retention beside running services in a disposable Debian guest.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if (($# != 2 || EUID != 0)) ||
    [[ $(systemd-detect-virt --vm) != qemu || $(ps -p 1 -o comm=) != systemd ||
       $(ip -o link show | wc -l) != 1 || -n $(ip -4 route show table all default) ||
       -n $(ip -6 route show table all default) ]]; then
    echo 'Usage on a disposable Debian QEMU guest without a NIC: verify-p7-cdr-archive-retention.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi

input=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")" && pwd -P)
mkdir -- "$out"
# Reuse the packaged Routing Trace test to provision the two ext4 volumes and real services.
bash "$repo/verify-p7-routing-archive-retention.sh" "$input" "$out/baseline"
systemctl stop luminor-sbc-routing-archive-retention.timer

service=luminor-sbc-cdr-archive-retention.service
timer=luminor-sbc-cdr-archive-retention.timer
base=/etc/luminor/sbc
policy=$base/cdr-archive-retention.json
tool=/usr/lib/luminor/sbc/journal-maintenance
archive=/mnt/proof-archive
cdr=$archive/cdr
journal_root=/mnt/proof-journal
authorization=$journal_root/cdr.recovery.json

due=11111111111111111111111111111111
young=22222222222222222222222222222222
recovered=33333333333333333333333333333333
recovered_receipt=44444444444444444444444444444444
old_receipt=55555555555555555555555555555555
baseline_due=ffffffffffffffffffffffffffffffff

trap 'journalctl --no-pager -u "$service" -u "$timer" >"$out/cdr-retention-systemd.log" || true' EXIT
dpkg-query -W -f='${Package} ${Version}\n' luminor-sbc-config >"$out/config-package.txt"
[[ $(systemctl is-enabled "$timer" 2>/dev/null || true) == disabled ]]
[[ $(systemctl show "$timer" -p ActiveState --value) == inactive ]]
systemctl start "$service"
[[ $(systemctl show "$service" -p ConditionResult --value) == no ]]
printf '%s\n' 'absent-policy-skipped' >"$out/negative-controls.txt"

python3 - "$cdr" "$out" "$due" "$young" "$recovered" "$recovered_receipt" "$old_receipt" <<'PY'
from pathlib import Path
import hashlib
import json
import sys
import time

cdr, out = map(Path, sys.argv[1:3])
due, young, recovered, recovered_receipt, old_receipt = sys.argv[3:]
now = time.time_ns()
old = now - 7200_000_000_000
data = b"synthetic CDR archive retention fixture\n"
digest = hashlib.sha256(data).hexdigest()
for ident, when, is_completed, has_recovery in (
    (due, old, False, False),
    (young, now, False, False),
    (recovered, old, False, True),
    (recovered_receipt, old, True, True),
    (old_receipt, old, True, False),
):
    receipt = {
        "rotation": {"id": ident, "predecessor": [1, 2]},
        "bytes": len(data),
        "sha256": digest,
        "archived_at_ns": when,
        "payload_suffix": ".cdr",
    }
    if is_completed:
        receipt["expired_at_ns"] = old
    else:
        (cdr / f"{ident}.cdr").write_bytes(data)
    (cdr / (ident + (".expired.json" if is_completed else ".json"))).write_text(json.dumps(receipt))
    if has_recovery:
        proof = {
            "version": 1, "device": 1, "inode": 2, "size": len(data), "offset": 0, "resume": 1,
            "sha256": digest, "gap_sha256": hashlib.sha256(data[:1]).hexdigest(),
        }
        path = cdr / f"{ident}.recovery.json"
        path.write_text(json.dumps(proof))
        path.chmod(0o644)
        if not is_completed:
            (out / "authorization-fixture.json").write_text(json.dumps(proof))
PY

snapshot() {
    local units=(luminor-sbc-signaling.service luminor-sbc-media.service
        luminor-sbc-cdr-spool.service postgresql@17-main.service)
    for unit in "${units[@]}"; do systemctl is-active --quiet "$unit"; done
    systemctl show -p Id,ActiveState,MainPID,InvocationID "${units[@]}"
    ip -o link show
    ip -o addr show
    ip -4 route show table all
    ip -6 route show table all
    ss -H -lntu | sort
}
snapshot >"$out/before.txt"
find "$archive/routing" -maxdepth 1 -type f -print0 | sort -z | xargs -0 sha256sum >"$out/routing-archives.sha256"
sha256sum "$cdr/"{2*,3*,4*} "$journal_root/"{routing,cdr}/events.log \
    "$base/"{opensips.cfg,rtpengine.conf} >"$out/protected.sha256"
sha256sum "$cdr/$due.cdr" "$cdr/$due.json" "$cdr/$old_receipt.expired.json" \
    "$cdr/$baseline_due.cdr" "$cdr/$baseline_due.json" >"$out/candidates.sha256"

set_policy() {
    printf '{"archive_root":"%s","max_age_seconds":3600%s}\n' "$1" "$2" >"$policy"
}
set_policy "$out" ''
if "$tool" expire-cdr >"$out/wrong-mount.log" 2>&1; then
    echo 'Unexpected success with a non-dedicated archive directory' >&2; exit 1
fi
grep -Fq 'expected a separate root-owned mount' "$out/wrong-mount.log"
set_policy "$journal_root" ''
if "$tool" expire-cdr >"$out/same-mount.log" 2>&1; then
    echo 'Unexpected success with one device for journals and archives' >&2; exit 1
fi
grep -Fq 'archives must use a different dedicated mount' "$out/same-mount.log"
printf '%s\n' wrong-mount same-mount >>"$out/negative-controls.txt"

set_policy "$archive" ',"receipt_max_age_seconds":0'
if "$tool" expire-cdr >"$out/invalid-policy.log" 2>&1; then
    echo 'Unexpected success with invalid receipt retention age' >&2; exit 1
fi
grep -Fq 'FAIL:' "$out/invalid-policy.log"
printf '%s\n' invalid-policy >>"$out/negative-controls.txt"

install -m 0644 "$out/authorization-fixture.json" "$authorization"
sha256sum "$authorization" >"$out/authorization.sha256"
set_policy "$archive" ''
without_receipt_policy=$("$tool" expire-cdr)
[[ $without_receipt_policy == '{"expired": [], "skipped": "cdr-recovery-active"}' ]]
printf '%s\n' "$without_receipt_policy" >"$out/cdr-skip-no-receipt-policy.json"
set_policy "$archive" ',"receipt_max_age_seconds":3600'
with_receipt_policy=$("$tool" expire-cdr)
[[ $with_receipt_policy == '{"expired": [], "purged_receipts": [], "skipped": "cdr-recovery-active"}' ]]
printf '%s\n' "$with_receipt_policy" >"$out/cdr-skip-with-receipt-policy.json"
sha256sum --check --strict "$out/candidates.sha256" "$out/authorization.sha256" >"$out/active-recovery-protected.log"
printf '%s\n' active-recovery-skip >>"$out/negative-controls.txt"
mv -- "$authorization" "$out/authorization-cleared.json"

install -d -m 0755 "/run/systemd/system/$timer.d"
cat >"/run/systemd/system/$timer.d/01-fixture-schedule.conf" <<'UNIT'
[Timer]
OnCalendar=
OnActiveSec=2s
RandomizedDelaySec=0
AccuracySec=10ms
UNIT
date +%s%N >"$out/sweep-start-ns"
cursor=$(journalctl -u "$service" -n 1 --show-cursor --no-pager -o cat | sed -n 's/^-- cursor: //p')
[[ -n $cursor ]]
systemctl daemon-reload
systemctl start "$timer"
for _ in {1..90}; do
    if [[ ! -e $cdr/$old_receipt.expired.json && -e $cdr/$due.expired.json &&
          ! -e $cdr/$due.cdr && ! -e $cdr/$baseline_due.cdr &&
          $(systemctl show "$service" -p ActiveState --value) == inactive ]]; then
        break
    fi
    sleep .2
done
systemctl show "$timer" -p LastTriggerUSec >"$out/timer-trigger.txt"
[[ -n $(systemctl show "$timer" -p LastTriggerUSec --value) ]]
systemctl stop "$timer"
journalctl -u "$service" --after-cursor="$cursor" --no-pager -o cat >"$out/opt-in-journal.log"
python3 - "$out" "$cdr" "$due" "$baseline_due" "$old_receipt" <<'PY'
from pathlib import Path
import json
import sys
import time

out, cdr = map(Path, sys.argv[1:3])
due, prior, old = sys.argv[3:]
expected = {"expired": [due, prior], "purged_receipts": [old]}
records = [json.loads(line) for line in (out / "opt-in-journal.log").read_text().splitlines()
           if line.startswith("{")]
assert records == [expected], records
start = int((out / "sweep-start-ns").read_text())
now = time.time_ns()
for ident in (due, prior):
    receipt = json.loads((cdr / f"{ident}.expired.json").read_text())
    assert type(receipt["expired_at_ns"]) is int and start <= receipt["expired_at_ns"] <= now, receipt
    assert not (cdr / f"{ident}.cdr").exists()
assert not (cdr / f"{old}.expired.json").exists()
PY
[[ $(systemctl show "$service" -p Result --value) == success ]]
next=$("$tool" expire-cdr)
[[ $next == '{"expired": [], "purged_receipts": []}' ]]
printf '%s\n' "$next" >"$out/idempotent-result.json"
sha256sum --check --strict "$out/protected.sha256" "$out/routing-archives.sha256" >"$out/protected-check.log"
snapshot | cmp "$out/before.txt" -
printf '%s\n' 'P7 CDR ARCHIVE RETENTION SYSTEMD PASS' | tee "$out/status.txt"
