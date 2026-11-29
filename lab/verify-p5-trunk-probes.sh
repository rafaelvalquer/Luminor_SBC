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
for address in 192.168.56.{10,20,30}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
python3 - "$repo/engines/opensips/templates/p1-trunks.example.json" <<'PY' > "$out/profile.json"
import json
from pathlib import Path
import sys

profile = json.loads(Path(sys.argv[1]).read_text())
profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a"]}
print(json.dumps(profile))
PY
python3 "$repo/engines/opensips/compile-trunks.py" "$out/profile.json" --out "$out/generated.cfg"
mv "$out/generated.cfg" "$out/config/opensips.cfg"
engine= responder=
cleanup() {
    for pid in "$responder" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
touch "$out/respond"
python3 -u - "$out/respond" <<'PY' > "$out/responder.log" 2>&1 &
from pathlib import Path
import socket
import sys

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as endpoint:
    endpoint.bind(("192.168.56.30", 5060))
    while True:
        datagram, remote = endpoint.recvfrom(8192)
        text = datagram.decode("ascii")
        start, *fields = text.split("\r\n")
        assert remote[0] == "192.168.56.20" and start.startswith("OPTIONS ")
        if not Path(sys.argv[1]).is_file():
            print("OPTIONS ignored")
            continue
        headers = dict(line.split(": ", 1) for line in fields if ": " in line)
        reply = ["SIP/2.0 200 OK", f"Via: {headers['Via']}", f"From: {headers['From']}",
                 f"To: {headers['To']};tag=probe", f"Call-ID: {headers['Call-ID']}",
                 f"CSeq: {headers['CSeq']}", "Content-Length: 0", "", ""]
        endpoint.sendto("\r\n".join(reply).encode("ascii"), remote)
        print("OPTIONS answered")
PY
responder=$!
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" \
    --module-dir /usr/lib/x86_64-linux-gnu/opensips/modules --logs "$out/engines" > "$out/launcher.log" 2>&1 &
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
rm -- "$out/respond"
wait_count 1 'Luminor trunk probe operator_a down (timeout)'
touch "$out/respond"
wait_count 2 'Luminor trunk probe operator_a up (200)'
grep -F 'Luminor trunk probe operator_a' "$out/engines/opensips.log" | tee "$out/transitions.log"
