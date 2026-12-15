#!/usr/bin/env bash
# Verify local OPTIONS timeout and recovery without a network outside loopback.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new evidence directory}")
if [[ ${2:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
ip link set lo up
for address in 192.168.56.{10,20,30,31}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
routing=${LUMINOR_LAB_PROBE_ROUTING:-0}
strategy=${LUMINOR_LAB_PROBE_STRATEGY:-priority}
transport=${LUMINOR_LAB_PROBE_TRANSPORT:-udp}
trace_availability=${LUMINOR_LAB_PROBE_TRACE_AVAILABILITY:-0}
[[ $trace_availability == 0 || ( $trace_availability == 1 && $routing == 1 && $transport == udp ) ]]
if [[ $routing == 1 && $transport != udp ]]; then
    echo 'Routing scenarios require UDP; use stream mode for OPTIONS only.' >&2
    exit 2
fi
if [[ $transport == tls ]]; then
    mkdir "$out/pki"
    bash "$repo/lab/generate-tls-lab-pki.sh" "$out/pki" P5-Probe-CA sbc uas > "$out/pki.log" 2>&1
fi
python3 - "$repo/engines/opensips/templates/p1-trunks.example.json" "$routing" "$strategy" "$transport" "$out" <<'PY' > "$out/profile.json"
import json
from pathlib import Path
import sys

profile = json.loads(Path(sys.argv[1]).read_text())
profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a"]}
if sys.argv[2] == "1":
    profile["trunk_probes"]["trunks"].append("operator_b")
    profile["route_groups"] = {"probe": {
        "strategy": "priority", "currency": "BRL", "availability": "probe",
        "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 10},
        ],
        "failover": {"retries": 1, "responses": [503]},
    }}
    group = profile["route_groups"]["probe"]
    strategy = sys.argv[3]
    if strategy == "weighted":
        group["strategy"] = "weighted"
        del group["failover"]
    elif strategy == "tariff":
        group["strategy"] = "least_cost"
        del group["failover"]
        group["members"][0]["cost_micros_per_minute"] = 20
        group["members"][0]["tariffs"] = [{
            "prefix": "70", "valid_from": "2020-01-01T00:00:00Z",
            "valid_until": "2037-01-01T00:00:00Z", "cost_micros_per_minute": 5,
        }]
    elif strategy != "priority":
        raise ValueError(f"unknown lab strategy: {strategy}")
    profile["routes"] = [{"inbound": "pbx", "route_group": "probe", "prefix": "70"}]
transport = sys.argv[4]
for trunk in profile["trunks"]:
    trunk["transport"] = transport
    if transport == "tls":
        trunk["port"] = 5061
if transport == "tls":
    pki = Path(sys.argv[5]) / "pki"
    profile["tls"] = {
        "certificate": str(pki / "sbc.pem"),
        "private_key": str(pki / "sbc-key.pem"),
        "ingress_ca": str(pki / "ca.pem"),
        "egress_ca": str(pki / "ca.pem"),
    }
print(json.dumps(profile))
PY
trace_options=()
if [[ $trace_availability == 1 ]]; then
    trace_options+=(--cdr-socket "$out/cdr.sock" --cdr-journal "$out/cdr.log" --cdr-node fixture-node
        --cdr-generation 12345678901234567890123456789012 --routing-trace --routing-trace-admission
        --routing-trace-journal "$out/routing.log" --routing-trace-availability)
fi
python3 "$repo/engines/opensips/compile-trunks.py" "$out/profile.json" --out "$out/generated.cfg" "${trace_options[@]}"
mv "$out/generated.cfg" "$out/config/opensips.cfg"
engine= responder=
cleanup() {
    for pid in "$responder" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
touch "$out/respond"
python3 -u "$repo/lab/sipp/probe-trunks.py" serve "$out" --transport "$transport" > "$out/responder.log" 2>&1 &
responder=$!
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" \
    --module-dir "${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}" --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
wait_count() {
    local expected=$1 needle=$2 actual
    for ((i=0; i<120; i++)); do
        if ! kill -0 "$engine" "$responder" 2>/dev/null; then break; fi
        actual=$(grep -Fc "$needle" "$out/engines/opensips.log" 2>/dev/null || true)
        if [[ ${actual:-0} -ge $expected ]]; then return; fi
        sleep .2
    done
    tail -n 30 "$out/launcher.log" "$out/engines/opensips.log" "$out/responder.log" >&2
    return 1
}
wait_count 1 'Luminor trunk probe operator_a up (200)'
if [[ $routing == 1 ]]; then
    wait_count 1 'Luminor trunk probe operator_b up (200)'
fi
if [[ $routing == 1 && $strategy == priority ]]; then
    touch "$out/retry"
    python3 "$repo/lab/sipp/probe-trunks.py" invite retry
    rm -- "$out/retry"
    grep -Fx 'INVITE retry 192.168.56.30' "$out/responder.log"
    grep -Fx 'INVITE retry 192.168.56.31' "$out/responder.log"
fi
rm -- "$out/respond"
wait_count 1 'Luminor trunk probe operator_a down (timeout)'
if [[ $routing == 1 ]]; then
    python3 "$repo/lab/sipp/probe-trunks.py" invite during
    grep -Fx 'INVITE during 192.168.56.31' "$out/responder.log"
    if grep -Fx 'INVITE during 192.168.56.30' "$out/responder.log"; then exit 1; fi
fi
touch "$out/respond"
wait_count 2 'Luminor trunk probe operator_a up (200)'
if [[ $routing == 1 ]]; then
    python3 "$repo/lab/sipp/probe-trunks.py" invite recovered
    grep -Fx 'INVITE recovered 192.168.56.30' "$out/responder.log"
    if grep -Fx 'INVITE recovered 192.168.56.31' "$out/responder.log"; then exit 1; fi
    touch "$out/silence-all"
    wait_count 2 'Luminor trunk probe operator_a down (timeout)'
    wait_count 1 'Luminor trunk probe operator_b down (timeout)'
    if [[ $trace_availability == 1 ]]; then
        python3 -B "$repo/lab/check-routing-availability-sip.py" "$out" | tee "$out/availability.json"
        rm -- "$out/silence-all"
        wait_count 3 'Luminor trunk probe operator_a up (200)'
        wait_count 2 'Luminor trunk probe operator_b up (200)'
        python3 "$repo/lab/sipp/probe-trunks.py" invite recovered
        [[ $(grep -c '^a3|' "$out/routing.log") == 4 ]]
    else
        python3 "$repo/lab/sipp/probe-trunks.py" invite unavailable
    fi
    if grep -F 'INVITE unavailable ' "$out/responder.log"; then exit 1; fi
    echo 'PASS: no healthy trunk returned 503 without an outbound INVITE'
fi
grep -F 'Luminor trunk probe operator_a' "$out/engines/opensips.log" | tee "$out/transitions.log"
