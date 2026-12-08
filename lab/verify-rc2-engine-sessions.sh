#!/usr/bin/env bash
# Exercise the two engine session quotas using local SIP and NG only.
set -euo pipefail
[[ $# == 4 ]] || { echo "Usage: $0 ARCHIVE SHA256SUMS OPENSIPS_MODULES NEW_OUTPUT" >&2; exit 2; }
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
archive=$(realpath -e -- "$1")
sums=$(realpath -e -- "$2")
modules=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
mkdir -m 0700 -- "$out"
cd -- "$out"
export PYTHONPATH="$repo/lab" PYTHONDONTWRITEBYTECODE=1
ip link set lo up
for suffix in 10 20 30 31 32 41; do ip addr add "192.168.56.$suffix/32" dev lo; done

python3 -B "$repo/installer/verify-transcoding-rc2.py" --install "$archive" "$sums" > install.json
python3 -B - "$repo" <<'PY'
import json
from pathlib import Path
import sys

profile = json.loads((Path(sys.argv[1]) / "engines/opensips/templates/p1-trunks.example.json").read_text())
profile["trunks"][0]["max_sessions"] = 5
profile["trunks"].extend([
    {"id": "pbx_b", "direction": "inbound", "address": "192.168.56.41", "port": 5060, "max_sessions": 5},
    {"id": "standard", "direction": "outbound", "address": "192.168.56.32", "port": 5060},
])
profile["ip_groups"] = {"ingress": {"members": ["pbx", "pbx_b"], "max_sessions": 5}}
profile["direction_limits"] = {"inbound": {"max_sessions": 5}}
profile["media_profiles"] = {
    "optimized": {"caller": "rtp", "callee": "rtp", "transcoding_engine": "luminor_optimized"},
}
profile["route_groups"] = {"operators": {
    "strategy": "priority", "currency": "BRL", "max_sessions": 5,
    "members": [
        {"trunk": name, "priority": priority, "cost_micros_per_minute": priority}
        for priority, name in enumerate(("operator_a", "operator_b"), start=1)
    ],
    "failover": {"retries": 1, "responses": [503]},
}}
profile["routes"] = [
    {"inbound": trunk, "number": number, "call_direction": "inbound", **fields}
    for trunk in ("pbx", "pbx_b")
    for number, fields in (
        ("7000", {"route_group": "operators", "media_profile": "optimized"}),
        ("7001", {"outbound": "standard"}),
    )
]
Path("profile.json").write_text(json.dumps(profile))
PY
python3 -B "$repo/engines/opensips/compile-trunks.py" profile.json --rc2-affinity \
    --rc2-standard-max-sessions 1 --rc2-optimized-max-sessions 1 --out opensips.cfg
sed -i "1i mpath=\"$modules/\"" opensips.cfg
sed -i '/^modparam("b2b_entities", "db_mode"/i modparam("tm", "fr_timeout", 3)' opensips.cfg
opensips -C -f opensips.cfg > parser.log 2>&1

pids=()
cleanup() {
    if (( "${#pids[@]}" )); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
for variant in reference optimized; do
    ng=22230
    port=30000
    if [[ $variant == optimized ]]; then ng=22231; port=30100; fi
    library="/opt/luminor/transcoding-engine/1.0.0-rc.2/$variant/lib/libbcg729.so.0"
    LD_PRELOAD="$library" rtpengine --config-file=none --foreground --log-stderr \
        --interface=192.168.56.20 --listen-ng="127.0.0.1:$ng" --table=-1 --delete-delay=0 \
        --port-min="$port" --port-max="$((port + 99))" > "$variant.log" 2>&1 &
    pids+=("$!")
done
python3 -B - <<'PY'
import time
from rtpengine_ng import exchange

for port in (22230, 22231):
    for _ in range(30):
        try:
            if exchange({"command": "ping"}, port=port).get("result") == "pong":
                break
        except OSError:
            pass
        time.sleep(.1)
    else:
        raise SystemExit(f"RTPengine did not become ready on {port}")
PY
opensips -F -f opensips.cfg > opensips.log 2>&1 &
pids+=("$!")
tcpdump --immediate-mode -i lo -U -w call.pcap udp > tcpdump.log 2>&1 &
capture=$!
pids+=("$capture")
sleep .7
kill -0 "${pids[@]}"
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
sipp -sf "$repo/lab/sipp/p0-uas.xml" -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
    -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -timeout 20s -timeout_error > bye-uas.log 2>&1 &
uas=$!
pids+=("$uas")
sleep .2
sipp 192.168.56.20:5060 -sf "$repo/lab/sipp/p0-uac.xml" -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
    -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -timeout 20s -timeout_error > bye-uac.log 2>&1 &
uac=$!
pids+=("$uac")
python3 -B - <<'PY' > bye-quota.json
import json
import socket
import time
from rtpengine_ng import exchange, summarize_session
from sip_cancel import SBC, finish, invite

for _ in range(30):
    calls = exchange({"command": "list", "limit": 10}, port=22231)["calls"]
    if len(calls) == 1:
        call = calls[0]
        reply = exchange({"command": "query", "call-id": call}, port=22231)
        streams = summarize_session(reply, call)["streams"]
        active = [stream for stream in streams if stream["rtp"] and (stream["packets"] or 0) > 0]
        if len(active) == 2:
            break
    time.sleep(.1)
else:
    raise SystemExit("Expected bidirectional media on Optimized before BYE")

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
    caller.bind(("192.168.56.41", 5060))
    caller.connect(SBC)
    caller.settimeout(2)
    denied = invite("7000", caller.getsockname()[0])
    caller.send(denied[0])
    finish(caller, denied, 503, "Luminor Optimized Engine Session Capacity Unavailable")

print(json.dumps({"session": call, "rejected_call_ids": [denied[3].split(": ", 1)[1]]}))
PY
wait "$uac"
wait "$uas"
python3 -B - <<'PY'
from rtpengine_ng import exchange

for port in (22230, 22231):
    reply = exchange({"command": "list", "limit": 10}, port=port)
    if reply.get("result") != "ok" or reply.get("calls") != []:
        raise SystemExit(f"Unexpected NG state after BYE on {port}: {reply}")
PY
python3 -B "$repo/lab/check-p2-sip-admission.py" 7000 --rc2-engine-sessions | tee result.json
kill -INT "$capture"
wait "$capture"
python3 -B "$repo/lab/sipp/extract-pcma.py" call.pcap uac.wav --endpoint 192.168.56.10 --port 21000 | tee bye-uac-rtp.txt
python3 -B "$repo/lab/sipp/extract-pcma.py" call.pcap uas.wav --endpoint 192.168.56.30 --port 22000 | tee bye-uas-rtp.txt
grep -F '200 packets, 0 duplicates, 0 missing samples' bye-uac-rtp.txt bye-uas-rtp.txt
python3 -B "$repo/lab/sipp/check-pcma-tones.py" uac.wav uas.wav | tee bye-tones.txt
tshark -n -r call.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
    -T fields -e udp.payload | python3 -B -c '
import json
from pathlib import Path
import sys

ids = [
    call.encode()
    for report in ("bye-quota.json", "result.json")
    for call in json.loads(Path(report).read_text())["rejected_call_ids"]
]
invites = [bytes.fromhex(line.strip()) for line in sys.stdin]
if not invites or any(call in packet for call in ids for packet in invites):
    raise SystemExit("Missing egress INVITE evidence or rejected INVITE leaked to a trunk")
'
if grep -Fq 'CAC counter underflow' opensips.log; then
    echo 'Unexpected CAC counter underflow' >&2
    exit 1
fi
