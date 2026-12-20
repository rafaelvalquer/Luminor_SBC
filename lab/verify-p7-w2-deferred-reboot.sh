#!/usr/bin/env bash
# Prove persistent journal and HEP queue recovery across a clean QEMU reboot.
set -Eeuo pipefail
umask 077
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
[[ $# == 5 && $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ $(systemd-detect-virt --vm) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
mode=$1
storage=$(realpath -e -- "$2")
profile=$(realpath -e -- "$3")
capture_id=$4
out=$(realpath -m -- "$5")
[[ $mode == prepare || $mode == check ]]
[[ $capture_id =~ ^[1-9][0-9]{0,9}$ ]] && ((capture_id <= 2147483647))
mountpoint -q "$storage"
[[ $(findmnt -n -o FSTYPE -T "$storage") == ext4 ]]
[[ $(findmnt -n -o FSTYPE -T "$(dirname "$out")") == ext4 ]]
storage_uuid=$(findmnt -n -o UUID -T "$storage")
evidence_uuid=$(findmnt -n -o UUID -T "$(dirname "$out")")
root_uuid=$(findmnt -n -o UUID -T /)
[[ $storage_uuid && $evidence_uuid && $root_uuid &&
   $storage_uuid != "$root_uuid" && $evidence_uuid != "$root_uuid" && $storage_uuid != "$evidence_uuid" ]]
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
export PYTHONPATH="$here"
queue=/var/lib/luminor-rtcp-capture
runtime=/run/luminor-sbc-signaling/opensips.cfg
capture=luminor-sbc-rtcp-capture.service
admission=luminor-sbc-rtcp-admission.service
pending() { find "$queue" -maxdepth 1 -type f -name '*.cdr' -printf . | wc -c; }
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }

ready() {
    local unit
    for unit in signaling media cdr-spool rtcp-capture rtcp-admission api agent; do
        systemctl is-active --quiet "luminor-sbc-$unit.service" || return 1
    done
    curl -fsS -o /dev/null --max-time 2 http://127.0.0.1:8080/ || return 1
    grep -Fqx 'modparam("rtp_relay", "codec_deferred_reoffers", 1)' "$runtime" || return 1
    grep -Fqx 'modparam("rtp_relay", "codec_transactions", 1)' "$runtime" || return 1
    grep -Fqx 'modparam("rtp_relay", "media_rtcp_windows", 2)' "$runtime"
}
for _ in {1..120}; do
    if ready; then break; fi
    sleep 1
done
ready
for unit in luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-alpha.target; do
    systemctl is-enabled --quiet "$unit"
done
wait_counts() {
    local expected_calls=$1 expected_windows=$2 result
    for _ in {1..90}; do
        result=$(pg -c "WITH refs AS (SELECT DISTINCT node,boot,logical_call FROM luminor.call_media_rtcp_window)
            SELECT count(*) || '|' || (SELECT count(*) FROM luminor.call_media_rtcp_window) || '|' ||
            count(*) FILTER (WHERE EXISTS (SELECT FROM luminor.commercial_session s
                WHERE (s.node,s.boot,s.logical_call)=(r.node,r.boot,r.logical_call)))
            FROM refs r")
        if [[ $result == "$expected_calls|$expected_windows|$expected_calls" ]]; then break; fi
        sleep 1
    done
    [[ $result == "$expected_calls|$expected_windows|$expected_calls" ]]
}
snapshot_reports() {
    pg -c 'COPY (SELECT * FROM luminor.call_media_rtcp_observation ORDER BY node,boot,logical_call,attempt,leg,capture_id,observed_us,reporter_ssrc,packet_type) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)'
}
snapshot_state() {
    sha256sum /etc/luminor/sbc/{opensips.cfg,rtpengine.conf,rtcp-w2.env,observability-compiler.env}
    for stream in cdr routing rtcp-window; do
        stat -c '%i %s %n' "$storage/$stream/events.log"
        sha256sum "$storage/$stream/events.log"
    done
    dpkg-query -W -f='${Package} ${Version}\n' luminor-sbc-config luminor-sbc-opensips-modules \
        luminor-sbc-rtpengine luminor-sbc-cdr-spool
}
snapshot_identity() {
    printf 'root=%s\njournal=%s\nevidence=%s\n' "$root_uuid" "$storage_uuid" "$evidence_uuid"
}

if [[ $mode == prepare ]]; then
    mkdir -m 0700 "$out"
    [[ $(pending) == 0 ]]
    bash "$here/verify-installed-rtcp-w2-deferred.sh" "$storage" "$profile" "$capture_id" "$out/before-matrix"
    wait_counts 12 96
    snapshot_reports >"$out/reports-before.csv"
    systemctl stop "$admission"
    trap 'systemctl start "$admission" || true' EXIT
    systemctl is-active --quiet "$capture"
    journal=$storage/rtcp-window/events.log
    cdr=$storage/cdr/events.log
    mkdir "$out/queued-case"
    w2_offset=$(stat -c%s "$journal")
    cdr_offset=$(stat -c%s "$cdr")
    tcpdump --immediate-mode -B 4096 -i lo -U -w "$out/queued-case/call.pcap" udp >"$out/queued-case/tcpdump.log" 2>&1 &
    cap=$!
    trap 'kill -INT "$cap" 2>/dev/null || true; wait "$cap" 2>/dev/null || true; systemctl start "$admission" || true' EXIT
    for _ in {1..100}; do
        if grep -Fqs 'listening on' "$out/queued-case/tcpdump.log"; then break; fi
        kill -0 "$cap"
        sleep .05
    done
    grep -Fq 'listening on' "$out/queued-case/tcpdump.log"
    timeout 120 python3 -E -B "$here/check-p2-deferred-reinvite-sip.py" deferred 1 --codec PCMA \
        --cancel-side caller --rtcp-report-blocks >"$out/queued-case/endpoints.jsonl" 2>&1
    sleep 1
    kill -INT "$cap"
    wait "$cap"
    trap 'systemctl start "$admission" || true' EXIT
    grep -Fxq '0 packets dropped by kernel' "$out/queued-case/tcpdump.log"
    wait_counts 15 120
    systemctl stop luminor-sbc-signaling.service luminor-sbc-media.service
    systemctl stop "$capture" luminor-sbc-cdr-spool.service
    [[ $(pending) -gt 0 ]]
    tail -c "+$((w2_offset + 1))" "$journal" >"$out/queued-case/windows.w2"
    tail -c "+$((cdr_offset + 1))" "$cdr" >"$out/queued-case/journal"
    python3 -E -B "$here/check-p7-w2-deferred-sip-journal.py" "$out/queued-case/call.pcap" \
        "$out/queued-case/windows.w2" "$out/queued-case/journal" >"$out/queued-case/w2-journal.json"
    # Identify the queued reports from their native session/path identity and
    # the complete receipts of this particular group of calls.
    python3 -E -B - "$queue" "$out/queued-case/windows.w2" "$here" "$capture_id" >"$out/queued-identities.json" <<'PYTHON'
import base64
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import sys

queue, journal, here = map(Path, sys.argv[1:4])
capture_id = int(sys.argv[4])
decode = run_path(str(here / "check-p7-rtcp-hep.py"))["chunks"]
identities = {}
windows = {}
lines = [line.split("|") for line in journal.read_text().splitlines()]
assert len(lines) == 24
for index in range(0, len(lines), 2):
    start, end = lines[index:index+2]
    assert start[0] == end[0] == "w2" and start[7] == "open" and end[7] in {"cut", "close"}
    assert start[1:7] == end[1:7] and start[8:10] == end[8:10]
    native = (start[5], start[8], int(start[11]))
    ref = tuple(start[1:5])
    assert identities.setdefault(native, ref) == ref
    lower, upper = int(start[12]), int(end[12])
    assert lower < upper
    windows.setdefault(native, []).append((int(start[9]), lower, upper, int(start[13]), int(start[14])))
counts = Counter()
expected = set()
rejected = 0
for entry in queue.glob("*.cdr"):
    raw = entry.read_bytes()
    assert sha256(raw[32:]).digest() == raw[:32]
    packet = decode(base64.b64decode(json.loads(raw[32:])["CDR"], validate=True))
    assert int.from_bytes(packet[12], "big") == capture_id
    report = json.loads(packet[15])
    path = report["luminor_path"]
    native = (sha256(packet[17]).hexdigest(), path["generation"], path["created_sec"] * 1_000_000 + path["created_usec"])
    counts[identities[native]] += 1
    observed = int.from_bytes(packet[9], "big") * 1_000_000 + int.from_bytes(packet[10], "big")
    pair = path["source_monologue"], path["destination_monologue"]
    matched = []
    for epoch, lower, upper, ingress, egress in windows[native]:
        if path["epoch"] != epoch or not lower <= observed < upper:
            continue
        if pair == (ingress, egress):
            matched.append("ingress")
        elif pair == (egress, ingress):
            matched.append("egress")
    if not matched:
        rejected += 1
        continue
    assert len(matched) == 1 and report["type"] in (200, 201)
    key = (*identities[native], matched[0], str(capture_id), str(observed), str(report["ssrc"]), str(report["type"]))
    assert key not in expected
    expected.add(key)
assert len(counts) == 3
assert len(expected) + rejected == sum(counts.values())
print(json.dumps({"queued": sum(counts.values()), "expected_keys": sorted(expected), "expected_rejected": rejected,
                  "identities": [{"node": k[0], "boot": k[1], "call": k[2], "attempt": k[3], "reports": v} for k, v in sorted(counts.items())]}))
PYTHON
    snapshot_reports >"$out/reports-at-shutdown.csv"
    cmp -s "$out/reports-before.csv" "$out/reports-at-shutdown.csv"
    (cd "$queue" && find . -maxdepth 1 -type f -name '*.cdr' -print0 | sort -z | xargs -0 sha256sum) >"$out/queue-before.sha256"
    [[ $(wc -l <"$out/queue-before.sha256") == "$(pending)" ]]
    journalctl -b --no-pager -u "$capture" -o cat | grep -F 'RTCP capture stopped' | tail -n 1 >"$out/capture-before.log"
    snapshot_state >"$out/state-before.txt"
    snapshot_identity >"$out/filesystems-before.txt"
    cat /proc/sys/kernel/random/boot_id >"$out/boot-before.txt"
    date +%s >"$out/epoch-before.txt"
    printf '%s\n' "$(pending)" >"$out/pending-before.txt"
    sync
    trap - EXIT
    printf 'W2_REBOOT_PREPARED queued=%s\n' "$(pending)"
else
    [[ -f $out/pending-before.txt && ! -e $out/boot-after.txt ]]
    cat /proc/sys/kernel/random/boot_id >"$out/boot-after.txt"
    ! cmp -s "$out/boot-before.txt" "$out/boot-after.txt"
    age=$(( $(date +%s) - $(cat "$out/epoch-before.txt") ))
    ((age >= 0 && age < 900))
    printf '%s\n' "$age" >"$out/reboot-age-seconds.txt"
    snapshot_identity >"$out/filesystems-after.txt"
    cmp -s "$out/filesystems-before.txt" "$out/filesystems-after.txt"
    snapshot_state >"$out/state-after.txt"
    cmp -s "$out/state-before.txt" "$out/state-after.txt"
    wait_counts 15 120
    for _ in {1..120}; do
        if [[ $(pending) == 0 ]]; then break; fi
        sleep 1
    done
    [[ $(pending) == 0 ]]
    systemctl stop "$capture"
    trap 'systemctl start "$capture" || true' EXIT
    journalctl -b --no-pager -u "$capture" -o cat | grep -F 'RTCP capture stopped' | tail -n 1 >"$out/capture-after.log"
    snapshot_reports >"$out/reports-after.csv"
    python3 -E -B - "$out" <<'PYTHON'
import csv
import json
from pathlib import Path
import re
import sys

out = Path(sys.argv[1])
def rows(name):
    with (out / name).open(newline="") as file:
        reader = csv.reader(file)
        columns = next(reader)
        values = [tuple(row) for row in reader]
    assert len(values) == len(set(values))
    return columns, set(values)

columns, old = rows("reports-before.csv")
after_columns, after = rows("reports-after.csv")
assert columns == after_columns and old <= after
new = after - old
keys = [columns.index(field) for field in ("node", "boot", "logical_call")]
actual = {tuple(row[i] for i in keys) for row in new}
queued = json.loads((out / "queued-identities.json").read_text())
expected = {(row["node"], row["boot"], row["call"]) for row in queued["identities"]}
assert actual == expected
key_fields = ("node", "boot", "logical_call", "attempt", "leg", "capture_id", "observed_us", "reporter_ssrc", "packet_type")
actual_keys = {tuple(row[columns.index(field)] for field in key_fields) for row in new}
assert actual_keys == {tuple(key) for key in queued["expected_keys"]}
stats = {name: int(value) for name, value in re.findall(r"(\w+)=(\d+)", (out / "capture-after.log").read_text())}
assert stats["durable_submissions"] == 0 and stats["expired_queue"] == 0 and stats["pending"] == 0
assert stats["conflicts"] == 0 and stats["ignored"] == 0 and stats["spool_errors"] == 0
assert stats["accepted"] == len(new)
assert stats["rejected"] == queued["expected_rejected"]
assert stats["accepted"] + stats["rejected"] == queued["queued"] == int((out / "pending-before.txt").read_text())
summary = {"previous_reports": len(old), "replayed_reports": len(new), "rejected": stats["rejected"], "pending": 0, "identities": len(actual)}
(out / "reboot-replay.json").write_text(json.dumps(summary) + "\n")
print(json.dumps(summary))
PYTHON
    systemctl start "$capture"
    trap - EXIT
    bash "$here/verify-installed-rtcp-w2-deferred.sh" "$storage" "$profile" "$capture_id" "$out/after-matrix"
    wait_counts 27 216
    printf 'W2_PERSISTENT_REBOOT=PASS\n'
fi
