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
python3 -B "$repo/lab/check-p2-sip-admission.py" 7000 --rc2-engine-sessions | tee result.json
kill -INT "$capture"
wait "$capture"
tshark -n -r call.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
    -T fields -e udp.payload | python3 -B -c '
import json
from pathlib import Path
import sys

ids = [call.encode() for call in json.loads(Path("result.json").read_text())["rejected_call_ids"]]
invites = [bytes.fromhex(line.strip()) for line in sys.stdin]
if not invites or any(call in packet for call in ids for packet in invites):
    raise SystemExit("Missing egress INVITE evidence or rejected INVITE leaked to a trunk")
'
