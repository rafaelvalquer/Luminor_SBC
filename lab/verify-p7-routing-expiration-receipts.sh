#!/usr/bin/env bash
# Verify optional Routing Trace expiration receipt retention in the packaged timer.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if (($# != 2 || EUID != 0)) ||
    [[ $(systemd-detect-virt --vm) != qemu || $(ps -p 1 -o comm=) != systemd ||
       $(ip -o link show | wc -l) != 1 || -n $(ip -4 route show table all default) ||
       -n $(ip -6 route show table all default) ]]; then
    echo 'Usage on a disposable Debian QEMU guest without a NIC: verify-p7-routing-expiration-receipts.sh INPUT_DIR NEW_EVIDENCE_DIR' >&2
    exit 2
fi

input=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
repo=$(cd -- "$(dirname -- "$0")" && pwd -P)
mkdir -- "$out"
# The baseline installs the package, starts the real services and tests the two-key policy.
bash "$repo/verify-p7-routing-archive-retention.sh" "$input" "$out/baseline"

service=luminor-sbc-routing-archive-retention.service
timer=luminor-sbc-routing-archive-retention.timer
base=/etc/luminor/sbc
policy=$base/routing-archive-retention.json
archive=/mnt/proof-archive
routing=$archive/routing
journal_root=/mnt/proof-journal
journal=$journal_root/routing/events.log

completed_old=11111111111111111111111111111111
completed_young=22222222222222222222222222222222
legacy_completed=33333333333333333333333333333333
interrupted=44444444444444444444444444444444
new_expiration=55555555555555555555555555555555
cdr_completed=66666666666666666666666666666666
active=cccccccccccccccccccccccccccccccc
systemctl stop "$timer"
trap 'journalctl --no-pager -u "$service" -u "$timer" >"$out/receipt-systemd.log" || true' EXIT

python3 - "$routing" "$completed_old" "$completed_young" "$legacy_completed" "$interrupted" \
    "$new_expiration" "$cdr_completed" "$active" <<'PY'
from pathlib import Path
import hashlib
import json
import sys
import time

routing = Path(sys.argv[1])
completed_old, completed_young, legacy_completed, interrupted, new_expiration, cdr_completed, active = sys.argv[2:]
now = time.time_ns()
old = now - 7200_000_000_000
data = b"synthetic receipt retention fixture\n"
for ident, completed_at, payload_exists, tombstone, suffix in (
    (completed_old, old, False, True, ".r1"),
    (completed_young, now, False, True, ".r1"),
    (legacy_completed, None, False, True, ".r1"),
    (interrupted, None, True, True, ".r1"),
    (new_expiration, None, True, False, ".r1"),
    (cdr_completed, old, False, True, ".cdr"),
    (active, old, False, True, ".r1"),
):
    if ident == active:
        # The baseline deliberately gave the active UUID a live archive copy.
        # Use a completed, old synthetic tombstone for the stronger receipt control.
        (routing / f"{ident}.r1").unlink()
        (routing / f"{ident}.json").unlink()
    if payload_exists:
        (routing / (ident + suffix)).write_bytes(data)
    receipt = {
        "rotation": {"id": ident},
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "archived_at_ns": old,
    }
    if completed_at is not None:
        receipt["expired_at_ns"] = completed_at
    if suffix != ".r1":
        receipt["payload_suffix"] = suffix
    (routing / (ident + (".expired.json" if tombstone else ".json"))).write_text(json.dumps(receipt))
PY

snapshot() {
    local units=(luminor-sbc-signaling.service luminor-sbc-media.service
        luminor-sbc-cdr-spool.service postgresql@17-main.service)
    systemctl is-active --quiet "${units[@]}"
    systemctl show -p Id,ActiveState,MainPID,InvocationID "${units[@]}"
    ip -o link show
    ip -o addr show
    ip -4 route show table all
    ip -6 route show table all
    ss -H -lntu | sort
}
snapshot >"$out/before.txt"
sha256sum "$routing/"{"$completed_young","$active","$cdr_completed"}.expired.json \
    "$archive/cdr/"* "$routing/"{b*,e*,f*} "$journal" "$journal.rotation.json" \
    "$journal_root/cdr/events.log" "$base/"{opensips.cfg,rtpengine.conf} >"$out/protected.sha256"
sha256sum "$routing/"*.json "$routing/"*.r1 >"$out/fixtures-before-invalid.sha256"

for invalid in true 0 -1 '"3600"'; do
    printf '{"archive_root":"%s","max_age_seconds":3600,"receipt_max_age_seconds":%s}\n' \
        "$archive" "$invalid" >"$policy"
    if /usr/lib/luminor/sbc/journal-maintenance expire-routing >>"$out/invalid-policy.log" 2>&1; then
        echo "Unexpected success for invalid receipt policy: $invalid" >&2
        exit 1
    fi
done
[[ $(grep -c 'FAIL:' "$out/invalid-policy.log") -eq 4 ]]
sha256sum --check --strict "$out/fixtures-before-invalid.sha256" >"$out/invalid-policy-protected.log"

# Temporarily keep incomplete/ordinary fixtures aside so the opt-out control exercises
# completed receipts, without spending the payload transitions reserved for opt-in.
install -d -m 0700 "$routing/.fixtures"
mv -- "$routing/"{"$interrupted".r1,"$interrupted".expired.json,"$new_expiration".r1,"$new_expiration".json} \
    "$routing/.fixtures/"
printf '{"archive_root":"%s","max_age_seconds":3600}\n' "$archive" >"$policy"
without_receipt_retention=$(/usr/lib/luminor/sbc/journal-maintenance expire-routing)
[[ $without_receipt_retention == '{"expired": []}' ]]
printf '%s\n' "$without_receipt_retention" >"$out/opt-out-result.json"
[[ -f $routing/$completed_old.expired.json && -f $routing/$legacy_completed.expired.json ]]
mv -- "$routing/.fixtures/"* "$routing/"
rmdir -- "$routing/.fixtures"

date +%s%N >"$out/sweep-start-ns"
printf '{"archive_root":"%s","max_age_seconds":3600,"receipt_max_age_seconds":3600}\n' "$archive" >"$policy"
cursor=$(journalctl -u "$service" -n 1 --show-cursor --no-pager -o cat | sed -n 's/^-- cursor: //p')
[[ -n $cursor ]]
systemctl start "$timer"
for _ in {1..90}; do
    if [[ ! -e $routing/$completed_old.expired.json && -e $routing/$new_expiration.expired.json &&
          ! -e $routing/$new_expiration.r1 && ! -e $routing/$interrupted.r1 &&
          $(systemctl show "$service" -p ActiveState --value) == inactive ]]; then
        break
    fi
    sleep .2
done
systemctl show "$timer" -p LastTriggerUSec >"$out/timer-trigger.txt"
[[ -n $(systemctl show "$timer" -p LastTriggerUSec --value) ]]
systemctl stop "$timer"
journalctl -u "$service" --after-cursor="$cursor" --no-pager -o cat >"$out/opt-in-journal.log"

python3 - "$out" "$routing" "$completed_old" "$legacy_completed" "$interrupted" "$new_expiration" <<'PY'
from pathlib import Path
import json
import sys
import time

out, routing = map(Path, sys.argv[1:3])
old, legacy, interrupted, new = sys.argv[3:]
expected = {"expired": [interrupted, new], "purged_receipts": [old]}
record = [json.loads(line) for line in (out / "opt-in-journal.log").read_text().splitlines()
          if line.startswith("{")]
assert record == [expected], record
assert not (routing / f"{old}.expired.json").exists()
start = int((out / "sweep-start-ns").read_text())
now = time.time_ns()
for ident in (legacy, interrupted, new):
    receipt = json.loads((routing / f"{ident}.expired.json").read_text())
    assert type(receipt["expired_at_ns"]) is int and start <= receipt["expired_at_ns"] <= now, receipt
    assert not (routing / f"{ident}.r1").exists()
    print(f'{ident}: fresh completion timestamp {receipt["expired_at_ns"]}')
PY
[[ $(systemctl show "$service" -p Result --value) == success ]]
next=$(/usr/lib/luminor/sbc/journal-maintenance expire-routing)
[[ $next == '{"expired": [], "purged_receipts": []}' ]]
printf '%s\n' "$next" >"$out/idempotent-result.json"
# A completion timestamp alongside a payload fails closed instead of unlinking either.
inconsistent=77777777777777777777777777777777
python3 - "$routing" "$inconsistent" <<'PY'
from pathlib import Path
import hashlib
import json
import sys
import time

routing = Path(sys.argv[1])
ident = sys.argv[2]
data = b"synthetic inconsistent tombstone\n"
stamp = time.time_ns() - 7200_000_000_000
(routing / f"{ident}.r1").write_bytes(data)
(routing / f"{ident}.expired.json").write_text(json.dumps({
    "rotation": {"id": ident},
    "bytes": len(data),
    "sha256": hashlib.sha256(data).hexdigest(),
    "archived_at_ns": stamp,
    "expired_at_ns": stamp,
}))
PY
sha256sum "$routing/$inconsistent.r1" "$routing/$inconsistent.expired.json" >"$out/inconsistent.sha256"
if /usr/lib/luminor/sbc/journal-maintenance expire-routing >"$out/inconsistent.log" 2>&1; then
    echo 'Unexpected success for a completion timestamp alongside a payload' >&2
    exit 1
fi
grep -Fq 'FAIL:' "$out/inconsistent.log"
sha256sum --check --strict "$out/inconsistent.sha256" >"$out/inconsistent-protected.log"
sha256sum --check --strict "$out/protected.sha256" >"$out/protected-check.log"
snapshot | cmp "$out/before.txt" -
printf '%s\n' 'P7 ROUTING EXPIRATION RECEIPTS SYSTEMD PASS' | tee "$out/status.txt"
