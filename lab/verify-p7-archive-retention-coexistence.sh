#!/usr/bin/env bash
# Compare fixed-rate PCMA blocks with the packaged CDR and Routing retention timers.
set -Eeuo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
umask 077

if [[ ${1:-} == --analyze ]]; then
    [[ $# == 2 ]]
    out=$(realpath -e -- "$2")
    lab=$(cd -- "$(dirname -- "$0")" && pwd -P)
    grep -Fxq 'P7 ARCHIVE RETENTION COEXISTENCE ACQUISITION PASS' "$out/acquisition-status.txt"
for label in A1 B1 B2 A2; do
    for index in 1 2; do
        call="$out/$label/call-$index"
        grep -Fqx '0 packets dropped by kernel' "$call/tcpdump.log"
        python3 -B "$lab/sipp/check-sip-dialogs.py" "$call/call.pcap" --setup-json "$call/setup.json" \
            >"$call/setup.log"
        python3 -B "$lab/sipp/extract-pcma.py" "$call/call.pcap" "$call/received-uac.wav" \
            --endpoint 192.168.56.10 --port 21000 >"$call/pcma-uac.log"
        python3 -B "$lab/sipp/extract-pcma.py" "$call/call.pcap" "$call/received-uas.wav" \
            --endpoint 192.168.56.30 --port 22000 >"$call/pcma-uas.log"
        grep -Fq '400 packets, 0 duplicates, 0 missing samples' "$call/pcma-uac.log"
        grep -Fq '400 packets, 0 duplicates, 0 missing samples' "$call/pcma-uas.log"
        python3 -B - "$call" "$lab/sipp/check-pcma-tones.py" >"$call/tones.txt" <<'PY'
from pathlib import Path
import runpy
import sys
import tempfile
import wave

call = Path(sys.argv[1])
verify = runpy.run_path(sys.argv[2])["verify"]
with tempfile.TemporaryDirectory() as temp:
    for name, tone in (("uac", 880), ("uas", 440)):
        with wave.open(str(call / f"received-{name}.wav"), "rb") as full:
            assert full.getnframes() == 64000
            for half in (1, 2):
                segment = str(Path(temp) / "half.wav")
                with wave.open(segment, "wb") as wav:
                    wav.setparams(full.getparams())
                    wav.writeframes(full.readframes(32000))
                print(f"{name} half {half}: {verify(segment, tone)}")
PY
    done
done
python3 - "$out" <<'PY'
from pathlib import Path
from decimal import Decimal
import csv, json, statistics, subprocess, sys

out = Path(sys.argv[1])
with (out / "telemetry.tsv").open() as file:
    telemetry = list(csv.DictReader(file, delimiter="\t"))
telemetry = [row for row in telemetry if row["cdr_replay_up"] == row["routing_replay_up"] == "1"
             or int(row["epoch_ns"]) >= int((out / "A1/call-1-launch.txt").read_text())]
assert len(telemetry) > 20
assert all(row["cdr_http"] == row["routing_http"] == "200" and
           row["cdr_replay_up"] == row["routing_replay_up"] == "1" for row in telemetry)
times = [int(row["epoch_ns"]) for row in telemetry]
result = {"endpoint_samples": len(times), "sample_max_gap_ms": max(b-a for a, b in zip(times, times[1:]))/1e6,
          "blocks": {}}
for label in ("A1", "B1", "B2", "A2"):
    block = out / label
    calls = []
    for index in (1, 2):
        call = block / f"call-{index}"
        data = subprocess.check_output(["tshark", "-n", "-r", str(call / "call.pcap"), "-d", "udp.port==21000,rtp",
                                       "-d", "udp.port==22000,rtp",
                                       "-Y", "ip.src==192.168.56.20 && rtp.p_type==8 && (udp.dstport==21000 || udp.dstport==22000)",
                                       "-T", "fields", "-e", "udp.dstport", "-e", "frame.time_epoch"], text=True)
        legs = {21000: [], 22000: []}
        for row in data.splitlines():
            port, epoch = row.split("\t")
            legs[int(port)].append(int(Decimal(epoch) * 1_000_000_000))
        assert all(len(frames) == 400 for frames in legs.values()), (label, index)
        setup = json.loads((call / "setup.json").read_text())
        info = {"setup_ms": setup["setup_ns"]/1e6,
                "max_rtp_gap_ms": max(b-a for frames in legs.values() for a,b in zip(frames, frames[1:]))/1e6,
                "overlap_setup": False}
        if label.startswith("B"):
            start = int((call / "sweep-start.txt").read_text())
            end = int((call / "sweep-finish.txt").read_text())
            anchors = [[int(value) for value in (call / f"sweep-anchor-{point}.txt").read_text().split()]
                       for point in ("before", "after")]
            # The clock readings bracket the realtime/monotonic offset; allow an
            # additional 2 ms on each side and reject large pre/post drift.
            offsets = [(realtime - after, realtime - before) for before, realtime, after in anchors]
            lower = min(item[0] for item in offsets) - 2_000_000
            upper = max(item[1] for item in offsets) + 2_000_000
            assert upper - lower <= 5_000_000, (label, index, offsets)
            service = dict(line.split("=", 1) for line in (call / "sweep-service.txt").read_text().splitlines())
            mono_start = int(service["ExecMainStartTimestampMonotonic"]) * 1000
            mono_end = int(service["ExecMainExitTimestampMonotonic"]) * 1000
            earliest_start, latest_start = mono_start + lower, mono_start + upper
            earliest_end, latest_end = mono_end + lower, mono_end + upper
            assert start <= earliest_start < latest_start < earliest_end <= latest_end <= end, (label, index, service)
            assert all(frames[0] <= earliest_start <= latest_start < frames[-1] for frames in legs.values()), (label, index, service)
            overlap_packets = {port: sum(latest_start <= t <= earliest_end for t in frames)
                               for port, frames in legs.items()}
            assert all(overlap_packets.values()), (label, index, overlap_packets)
            elapsed_ms = (mono_end - mono_start)/1e6
            assert elapsed_ms > 0
            info.update(stream=(call / "sweep-stream.txt").read_text().strip(),
                        sweep_ms=elapsed_ms,
                        sweep_observed_window_ms=(end-start)/1e6,
                        realtime_uncertainty_ms=(upper-lower)/1e6,
                        rtp_packets_in_sweep=overlap_packets,
                        endpoint_samples_in_external_window=sum(start <= t <= end for t in times),
                        endpoint_samples_in_sweep=sum(latest_start <= t <= earliest_end for t in times))
        calls.append(info)
    launches = [int((block / f"call-{index}-launch.txt").read_text()) for index in (1, 2)]
    result["blocks"][label] = {"launch_delta_s": (launches[1] - launches[0])/1e9, "calls": calls}
for arm in ("A", "B"):
    values = [call for label, block in result["blocks"].items() if label[0] == arm for call in block["calls"]]
    result[arm] = {"median_setup_ms": statistics.median(x["setup_ms"] for x in values),
                   "median_max_rtp_gap_ms": statistics.median(x["max_rtp_gap_ms"] for x in values)}
(out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
PY
    printf '%s\n' 'P7 ARCHIVE RETENTION COEXISTENCE FUNCTIONAL PASS; CAPACITY QG7 PENDING' | tee "$out/status.txt"
    exit 0
fi

[[ $# == 2 && $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ps -p 1 -o comm=) == systemd ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
input=$(realpath -e -- "$1")
out=$(realpath -m -- "$2")
lab=$(cd -- "$(dirname -- "$0")" && pwd -P)
mkdir -- "$out"
bash "$lab/verify-p7-routing-archive-retention.sh" "$input" "$out/baseline"
systemctl stop luminor-sbc-routing-archive-retention.timer
archive=/mnt/proof-archive
journal_root=/mnt/proof-journal
config=/etc/luminor/sbc
sip=luminor-sbc-signaling.service
media=luminor-sbc-media.service
spool=luminor-sbc-cdr-spool.service
ns=luminor-retention-comparison
metric_socket=/run/luminor-cdr-metrics/metrics.sock
ng=$lab/rtpengine_ng.py
calls=0
sampler=
call_pid=
trap '
    for pid in "$sampler" "$call_pid"; do if [[ $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; done
    journalctl --no-pager -u "$sip" -u "$media" -u "$spool" \
        -u luminor-sbc-cdr-archive-retention.service -u luminor-sbc-routing-archive-retention.service \
        >"$out/comparison-systemd.log" || true' EXIT

# Switch to the same Standard writer and private namespace once, before measurements.
systemctl stop "$sip" "$media"
ip netns add "$ns"
ip -n "$ns" link set lo up
for suffix in 10 20 30 31; do ip -n "$ns" addr add "192.168.56.$suffix/32" dev lo; done
for unit in "$sip" "$media"; do
    install -d -m 0755 "/run/systemd/system/$unit.d"
    printf '[Service]\nNetworkNamespacePath=/run/netns/%s\n' "$ns" \
        >"/run/systemd/system/$unit.d/01-p7-coexistence.conf"
done
cat >>"/run/systemd/system/$sip.d/01-p7-coexistence.conf" <<UNIT
DynamicUser=no
User=opensips
Group=opensips
SupplementaryGroups=luminor-sbc-evi
ReadWritePaths=$journal_root
UNIT
python3 - "$input/profile.json" "$out/profile.json" <<'PY'
from pathlib import Path
import json, sys
profile = json.loads(Path(sys.argv[1]).read_text())
profile["observability"] = {"level": "standard"}
profile["routes"] = [{"inbound": "pbx", "number": "7000", "route_group": "coexistence"}]
profile["route_groups"] = {"coexistence": {"strategy": "least_cost", "currency": "BRL",
    "members": [{"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 1}]}}
Path(sys.argv[2]).write_text(json.dumps(profile) + "\n")
PY
LUMINOR_OBSERVABILITY_NODE=proof-node LUMINOR_OBSERVABILITY_GENERATION=1234567890abcdef1234567890abcdef \
LUMINOR_OBSERVABILITY_CDR_SOCKET=/run/luminor-sbc-evi/evi.sock \
LUMINOR_OBSERVABILITY_CDR_JOURNAL="$journal_root/cdr/events.log" \
LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$journal_root/routing/events.log" \
    python3 -B /opt/luminor/sbc/lib/opensips/compile-trunks.py "$out/profile.json" --out "$out/opensips.cfg"
install -m 0644 "$out/opensips.cfg" "$config/opensips.cfg"
systemctl daemon-reload
systemctl start "$sip"
for _ in {1..60}; do
    if ip netns exec "$ns" ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    sleep .2
done
ip netns exec "$ns" ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'

snapshot() {
    for unit in "$sip" "$media" "$spool" postgresql@17-main.service; do
        systemctl is-active --quiet "$unit"
        systemctl show "$unit" -p Id,MainPID,InvocationID,ActiveState
    done
    ip -o addr show
    ip -4 route show table all
    ip -6 route show table all
    ss -H -lntu | sort
    ip -n "$ns" -o addr show
    ip -n "$ns" -4 route show table all
    ip -n "$ns" -6 route show table all
    ip netns exec "$ns" ss -H -lntu | sort
    sha256sum "$config/"{opensips.cfg,rtpengine.conf}
}
snapshot >"$out/before.txt"
printf '%s\n' 'ABBA, duas chamadas iniciadas com intervalo fixo de 20 s por bloco' >"$out/cadence.txt"

for stream in cdr routing; do
    mv -- "$archive/$stream" "$archive/baseline-$stream"
    printf '{"archive_root":"%s","max_age_seconds":3600,"receipt_max_age_seconds":3600}\n' \
        "$archive" >"$config/$stream-archive-retention.json"
    timer="luminor-sbc-$stream-archive-retention.timer"
    [[ $(systemctl is-enabled "$timer" 2>/dev/null || true) == disabled ]]
    install -d -m 0755 "/run/systemd/system/$timer.d"
    cat >"/run/systemd/system/$timer.d/01-fixture-schedule.conf" <<'UNIT'
[Timer]
OnCalendar=
OnActiveSec=25ms
AccuracySec=10ms
RandomizedDelaySec=0
UNIT
    service="luminor-sbc-$stream-archive-retention.service"
    install -d -m 0755 "/run/systemd/system/$service.d"
    printf '[Service]\nRemainAfterExit=yes\n' >"/run/systemd/system/$service.d/01-fixture-timing.conf"
done
systemctl daemon-reload

# Prepare media outside the timed windows and defer all PCAP analysis.
mkdir -- "$out/tones"
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=8' -ac 1 -f alaw "$out/tones/uac.alaw"
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=8' -ac 1 -f alaw "$out/tones/uas.alaw"
sed 's/milliseconds="5500"/milliseconds="9500"/' "$lab/sipp/p0-uac.xml" >"$out/tones/uac.xml"
capture_call() (
    set -Eeuo pipefail
    mkdir -- "$1"
    cd -- "$1"
    scenarios=$2
    ln -s "$3/uac.alaw" uac.alaw
    ln -s "$3/uas.alaw" uas.alaw
    capture= callee=
    trap 'for pid in "$callee" "$capture"; do if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi; done' EXIT
    tcpdump --immediate-mode -B 4096 -ni lo -U -s0 -w call.pcap udp >tcpdump.log 2>&1 &
    capture=$!
    sipp -sf "$scenarios/p0-uas.xml" -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
        -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -timeout 30s -timeout_error >uas.log 2>&1 &
    callee=$!
    sleep .5
    kill -0 "$capture" "$callee"
    sipp 192.168.56.20:5060 -sf "$3/uac.xml" -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -timeout 30s -timeout_error >uac.log 2>&1
    wait "$callee"
    callee=
    kill -TERM "$capture"
    wait "$capture"
    capture=
)
export -f capture_call

python3 -u - "$metric_socket" "$out/telemetry.tsv" "$out/end-samples" <<'PY' &
from pathlib import Path
import re, subprocess, sys, time
sock, filename, stop = map(Path, sys.argv[1:])
names = ("luminor_sbc_cdr_journal_replay_up", "luminor_sbc_routing_trace_journal_replay_up")
channels = ("metrics", "routing/metrics")
with filename.open("w", buffering=1) as report:
    report.write("epoch_ns\tcdr_http\tcdr_replay_up\trouting_http\trouting_replay_up\n")
    target = time.monotonic()
    while not stop.exists():
        start = time.time_ns()
        values = []
        for suffix, name in zip(channels, names):
            result = subprocess.run(["curl", "-sS", "--max-time", "1", "--unix-socket", str(sock),
                                     "-w", "\n%{http_code}", "http://localhost/" + suffix],
                                    capture_output=True, text=True)
            body, _, code = result.stdout.rpartition("\n")
            found = re.search(rf"^{name} ([01])$", body, re.M)
            values.extend((code if result.returncode == 0 else "000", found[1] if found else "-"))
        report.write(f"{start}\t" + "\t".join(values) + "\n")
        target += 0.4
        time.sleep(max(0.0, target - time.monotonic()))
PY
sampler=$!
for _ in {1..50}; do
    if [[ -f $out/telemetry.tsv ]] && grep -q $'\t200\t1\t200\t1$' "$out/telemetry.tsv"; then break; fi
    sleep .2
done
grep -q $'\t200\t1\t200\t1$' "$out/telemetry.tsv"

seed_archives() {
    python3 - "$archive" <<'PY'
from pathlib import Path
import hashlib, json, sys, time
root = Path(sys.argv[1])
old = time.time_ns() - 7200_000_000_000
for stream, suffix in (("cdr", ".cdr"), ("routing", ".r1")):
    folder = root / stream
    folder.mkdir(mode=0o700)
    for sequence in range(1, 41):
        key = f"{sequence:032x}"
        payload = (f"synthetic {stream} archive {sequence:02d}\n".encode() * 160)[:4096]
        receipt = {"rotation": {"id": key}, "bytes": len(payload),
                   "sha256": hashlib.sha256(payload).hexdigest(),
                   "archived_at_ns": old, "payload_suffix": suffix}
        if sequence > 24:
            receipt["expired_at_ns"] = old
            (folder / f"{key}.expired.json").write_text(json.dumps(receipt))
        else:
            (folder / (key + suffix)).write_bytes(payload)
            (folder / f"{key}.json").write_text(json.dumps(receipt))
PY
}

call_list() {
    ip netns exec "$ns" python3 -B "$ng" list
}
assert_empty() {
    python3 -c 'import json,sys; assert json.load(sys.stdin)["calls"] == []'
}

wait_for_media() {
    ip netns exec "$ns" python3 -B - "$ng" <<'PY'
import importlib.util
import json
import sys
import time

spec = importlib.util.spec_from_file_location("probe_ng", sys.argv[1])
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
deadline = time.monotonic() + 10
while time.monotonic() < deadline:
    calls = probe.request("list")["calls"]
    if len(calls) == 1:
        result = probe.request("query", calls[0])
        active = [stream for stream in result["streams"] if stream["rtp"] and (stream["packets"] or 0) > 0]
        if len(active) == 2:
            print(json.dumps({"ready_utc_ns": time.time_ns(), "streams": active}))
            break
    time.sleep(.08)
else:
    raise SystemExit("both RTP legs did not start forwarding")
PY
}

clock_anchor() {
    python3 - <<'PY'
import time
samples = []
for _ in range(16):
    before = time.monotonic_ns()
    realtime = time.time_ns()
    after = time.monotonic_ns()
    samples.append((before, realtime, after))
print(*min(samples, key=lambda item: item[2] - item[0]))
PY
}

trigger_sweep() {
    local stream=$1 call=$2 timer service cursor completed=0
    timer="luminor-sbc-$stream-archive-retention.timer"
    service="luminor-sbc-$stream-archive-retention.service"
    cursor=$(journalctl -n 1 --show-cursor --no-pager -o cat | sed -n 's/^-- cursor: //p')
    printf '%s\n' "$stream" >"$call/sweep-stream.txt"
    clock_anchor >"$call/sweep-anchor-before.txt"
    date +%s%N >"$call/sweep-start.txt"
    systemctl start "$timer"
    for _ in {1..120}; do
        if [[ ! -e $archive/$stream/00000000000000000000000000000028.expired.json &&
              $(systemctl show "$service" -p SubState --value) == exited ]]; then
            completed=1
            break
        fi
        sleep .05
    done
    [[ $completed == 1 ]]
    date +%s%N >"$call/sweep-finish.txt"
    clock_anchor >"$call/sweep-anchor-after.txt"
    systemctl show "$service" -p ExecMainStartTimestampMonotonic -p ExecMainExitTimestampMonotonic \
        -p CPUUsageNSec -p Result >"$call/sweep-service.txt"
    systemctl show "$timer" -p LastTriggerUSec >"$call/timer-trigger.txt"
    grep -Fxq 'Result=success' "$call/sweep-service.txt"
    grep -Eq '^ExecMainStartTimestampMonotonic=[1-9][0-9]*$' "$call/sweep-service.txt"
    grep -Eq '^ExecMainExitTimestampMonotonic=[1-9][0-9]*$' "$call/sweep-service.txt"
    systemctl stop "$timer" "$service"
    journalctl -u "$service" --after-cursor="$cursor" --no-pager -o cat >"$call/sweep.log"
    python3 - "$call/sweep.log" <<'PY'
from pathlib import Path
import json, sys
rows = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()
        if line.startswith("{")]
expected = {"expired": [f"{i:032x}" for i in range(1, 25)],
            "purged_receipts": [f"{i:032x}" for i in range(25, 41)]}
assert rows == [expected], rows
PY
}

wait_until() {
    python3 - "$1" <<'PY'
import sys, time
left = (int(sys.argv[1]) - time.time_ns()) / 1e9
if left < -1:
    raise SystemExit("call preparation missed the fixed block cadence")
time.sleep(max(0.0, left))
PY
}

for label in A1 B1 B2 A2; do
    seed_archives
    block="$out/$label"
    mkdir -- "$block"
    begin=$(date +%s%N)
    for index in 1 2; do
        wait_until "$((begin + (index - 1) * 20000000000))"
        call="$block/call-$index"
        date +%s%N >"$block/call-$index-launch.txt"
        ip netns exec "$ns" bash -c 'capture_call "$@"' _ "$call" "$lab/sipp" "$out/tones" \
            >"$block/call-$index.log" 2>&1 &
        call_pid=$!
        wait_for_media >"$block/call-$index-rtp-ready.json"
        if [[ $label == B* ]]; then
            if ((index == 1)); then trigger_sweep cdr "$call"; else trigger_sweep routing "$call"; fi
        fi
        wait "$call_pid"
        call_pid=
        call_list | tee "$call/remaining-sessions.json" | assert_empty
        calls=$((calls + 1))
    done
    for stream in cdr routing; do mv -- "$archive/$stream" "$archive/$label-$stream"; done
    snapshot | cmp "$out/before.txt" -
done

for _ in {1..34}; do
    rows=$(runuser -u postgres -- psql -XAt -d luminor_retention_proof \
        -c "SELECT (SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.call_routing_attempt),(SELECT count(*) FROM luminor.cdr_milestone)")
    IFS='|' read -r sessions attempts milestones <<<"$rows"
    if [[ $sessions == "$calls" && $attempts == "$calls" && $milestones -ge "$calls" ]]; then break; fi
    sleep .3
done
[[ $sessions == "$calls" && $attempts == "$calls" && $milestones -ge "$calls" ]]
printf 'sessions=%s\nattempts=%s\nmilestones=%s\n' "$sessions" "$attempts" "$milestones" >"$out/postgresql.txt"
[[ $(wc -l <"$journal_root/cdr/events.log") -ge $calls && $(wc -l <"$journal_root/routing/events.log") -ge $calls ]]
wc -l "$journal_root/"{cdr,routing}/events.log >"$out/journal-records.txt"
touch "$out/end-samples"
wait "$sampler"
sampler=
snapshot | cmp "$out/before.txt" -
printf '%s\n' 'P7 ARCHIVE RETENTION COEXISTENCE ACQUISITION PASS' | tee "$out/acquisition-status.txt"
