#!/bin/bash
set -euo pipefail
umask 077
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" &&
   -z $(ip route show default) && -z $(ip -6 route show default) ]]
calls=$1
cps=$2
[[ $cps =~ ^(1|2|4|8)$ && ( $calls == 1 || $calls == $((60*cps)) ) ]]
concurrent=$((5*cps))
capture_interface=${3:-lo}
sed 's/5500/3600/' p0-uac.xml > pilot-uac.xml
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=440:sample_rate=8000:duration=2 -f alaw uac.alaw
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=880:sample_rate=8000:duration=2 -f alaw uas.alaw
capture=
callee=
cleanup() {
    for pid in "$callee" "$capture"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' TERM INT
tcpdump -B 16384 -ni "$capture_interface" -w pilot.pcap udp > capture.log 2>&1 &
capture=$!
sipp -sf p0-uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 -min_rtp_port 22000 -max_rtp_port 22099 \
    -m "$calls" -l "$concurrent" -timeout 80s -timeout_error -trace_stat -stf uas.csv > uas.log 2>&1 &
callee=$!
sleep .4
sipp 192.168.56.20:5060 -sf pilot-uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 -min_rtp_port 21000 -max_rtp_port 21099 \
    -r "$cps" -rp 1000 -m "$calls" -l "$concurrent" -timeout 80s -timeout_error -trace_stat -stf uac.csv > uac.log 2>&1
wait "$callee"
callee=
sleep .4
kill -INT "$capture"
wait "$capture"
capture=
grep -Fxq '0 packets dropped by kernel' capture.log
sha256sum pilot.pcap > pcap.sha256
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
python3 -B "$root/lab/performance/verify_routed_pcma.py" pilot.pcap "$calls" > rtp.json
python3 - "$calls" <<'PY'
import csv
import json
from pathlib import Path
import subprocess
import sys

summary = {}
for leg, port in (("uac", 21000), ("uas", 22000)):
    with Path(f"{leg}.csv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter=";"))
        row = rows[-1]
    succeeded, failed = int(row["SuccessfulCall(C)"]), int(row["FailedCall(C)"])
    assert succeeded == int(sys.argv[1]) and failed == 0, (leg, succeeded, failed)
    packets = subprocess.check_output(["tshark", "-n", "-r", "pilot.pcap", "-Y",
        f"ip.src==192.168.56.20 && udp.dstport>={port} && udp.dstport<={port+99}",
        "-T", "fields", "-e", "frame.number"], stderr=subprocess.DEVNULL)
    observed = len(packets.splitlines())
    assert observed >= 90 * succeeded, (leg, observed)
    summary[leg] = {"completed": succeeded, "failed": failed, "received_media_packets": observed,
                    "peak_sampled_calls": max(int(sample["CurrentCall"]) for sample in rows),
                    "retransmissions": int(row["Retransmissions(C)"])}
summary["rtp_sha256"] = __import__("hashlib").sha256(Path("rtp.json").read_bytes()).hexdigest()
summary["pcap_sha256"] = Path("pcap.sha256").read_text().split()[0]
print(json.dumps(summary))
PY
