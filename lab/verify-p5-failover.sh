#!/usr/bin/env bash
# Exercise native B2B retry and require anchored RTP on the alternate leg.
set -euo pipefail
umask 077
out=$(realpath -m -- "${1:?use a new evidence directory}")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
if [[ ${2:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
ip link set lo up
for address in 192.168.56.{10,20,30,31}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
python3 "$repo/engines/opensips/compile-trunks.py" "$repo/engines/opensips/templates/p1-trunks.example.json" \
    --out "$out/config/p5-lab.cfg"
python3 - "$out/config" "${LUMINOR_LAB_REANCHOR:-0}" <<'PY'
from pathlib import Path
import sys

directory = Path(sys.argv[1])
config = (directory / 'p5-lab.cfg').read_text()
original = 'if (!b2b_init_request("top hiding")) {'
assert config.count(original) == 1
config = config.replace(original, '''if (!b2b_server_new("inbound") || !b2b_client_new("primary", $ru) ||
        !b2b_init_request("p5_lab_failover", , , "p5_lab_reply")) {''')
config += '''
route[p5_lab_reply] {
    if ($rm == "INVITE" && $rs == 503 && $b2b_logic.entity(id) == "primary") {
        if (b2b_client_new("alternate", "sip:7000@192.168.56.31:5060") && b2b_bridge_retry("alternate")) {
            exit;
        }
    }
    b2b_handle_reply();
}
'''
if sys.argv[2] == '1':
    config = config.replace('        if (b2b_client_new("alternate"',
                            '        $b2b_logic.ctx(p5_retry_anchor) = "1";\n'
                            '        if (b2b_client_new("alternate"', 1)
    config += '''
local_route {
    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(p5_retry_anchor) == "1") {
        $b2b_logic.ctx(p5_retry_anchor) = NULL;
        rtp_relay_engage("rtpengine");
    }
}
'''
(directory / 'opensips.cfg').write_text(config)
PY
modules=${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}
engine= primary=
cleanup() {
    for pid in "$primary" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" --module-dir "$modules" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
for ((i=0; i<80; i++)); do
    kill -0 "$engine"
    if ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null
mkdir "$out/primary"
(
    cd "$out/primary"
    exec sipp -sf "$repo/lab/sipp/p5-failover-primary.xml" -i 192.168.56.30 -p 5060 \
        -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > sipp.log 2>&1
) &
primary=$!
sleep .25
kill -0 "$primary"
call_exit=0
bash "$repo/lab/sipp/verify-published-call.sh" "$out/call" 192.168.56.20 7000 192.168.56.31 \
    > "$out/call-results.txt" 2>&1 || call_exit=$?
wait "$primary"
primary=
cat "$out/call-results.txt"
tshark -r "$out/call/call.pcap" -Y '(sip.Method == "INVITE" && ip.src == 192.168.56.20) || sip.Status-Code == 503' \
    -T fields -e ip.src -e ip.dst -e sip.Method -e sip.Status-Code > "$out/attempts.tsv"
python3 - "$out/attempts.tsv" <<'PY'
from pathlib import Path
import sys

rows = list(dict.fromkeys(Path(sys.argv[1]).read_text().splitlines()))
expected = ["192.168.56.20\t192.168.56.30\tINVITE\t", "192.168.56.30\t192.168.56.20\t\t503",
            "192.168.56.20\t192.168.56.31\tINVITE\t"]
if rows != expected:
    raise SystemExit(f'Unexpected failover sequence: {rows}')
print('PASS: primary returned 503 and only the configured alternate received the retry')
PY
sha256sum "$out/call/call.pcap" > "$out/SHA256SUMS"
tshark -r "$out/call/call.pcap" \
    -Y 'udp && ((ip.src == 192.168.56.10 && ip.dst == 192.168.56.31) || (ip.src == 192.168.56.31 && ip.dst == 192.168.56.10))' \
    -T fields -e ip.src -e ip.dst -e udp.dstport > "$out/direct-media.tsv"
if [[ -s $out/direct-media.tsv ]]; then
    printf 'FAIL: %s packets traveled directly between the lab endpoints\n' "$(wc -l < "$out/direct-media.tsv")" >&2
    exit 1
fi
if [[ $call_exit == 0 ]]; then
    python3 "$repo/lab/rtpengine_ng.py" list > "$out/sessions-after.json"
    python3 - "$out/sessions-after.json" <<'PY'
import json
from pathlib import Path
import sys

if json.loads(Path(sys.argv[1]).read_text())["calls"] != []:
    raise SystemExit('FAIL: RTPengine retained a session after BYE')
print('PASS: no RTPengine sessions after BYE')
PY
fi
exit "$call_exit"
