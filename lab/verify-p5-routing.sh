#!/usr/bin/env bash
# Compare compiled routing decisions with outbound SIP captured in an isolated namespace.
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
for address in 192.168.56.{10,20,30,31,40}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
python3 - "$repo" "$out" <<'PY'
import json
from pathlib import Path
import sys

repo, out = map(Path, sys.argv[1:])
profile = json.loads((repo / 'engines/opensips/templates/p1-trunks.example.json').read_text())
profile['routes'] = [
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '7'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '71'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '7100'},
]
(out / 'profile.json').write_text(json.dumps(profile))
PY
compiler="$repo/engines/opensips/compile-trunks.py"
python3 "$compiler" "$out/profile.json" --out "$out/config/routing.cfg"
mv -- "$out/config/routing.cfg" "$out/config/opensips.cfg"
module=$(find /usr/lib -name b2b_logic.so -print -quit)
test -n "$module"
engine= capture=
cleanup() {
    for pid in "$capture" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" --module-dir "${module%/*}" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
for ((i=0; i<80; i++)); do
    kill -0 "$engine"
    if ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null
artifact=$(sha256sum "$out/config/opensips.cfg" | cut -d ' ' -f1)
for case in 7100:30:operator_a:number 712345:31:operator_b:prefix 765432:30:operator_a:prefix; do
    IFS=: read -r number octet trunk selector <<< "$case"
    target=192.168.56.$octet
    python3 "$compiler" "$out/profile.json" --simulate pbx "$number" > "$out/$number.json"
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/$number" 192.168.56.20 "$number" "$target"
    tshark -r "$out/$number/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
        -T fields -e ip.dst -e sip.r-uri | sort -u > "$out/$number/invite.tsv"
    python3 - "$out" "$number" "$target" "$trunk" "$selector" "$artifact" <<'PY'
import json
from pathlib import Path
import sys

out, number, target, trunk, selector, sha = sys.argv[1:]
out = Path(out)
result = json.loads((out / f'{number}.json').read_text())
route = result['selected']
expected_uri = f'sip:{number}@{target}:5060'
invite = (out / number / 'invite.tsv').read_text().splitlines()
if (result['artifact_sha256'] != sha or route['outbound'] != trunk or route['selector'] != selector
        or route['uri'] != expected_uri or invite != [f'{target}\t{expected_uri}']):
    raise SystemExit(f'Unexpected routing decision or capture for {number}: {result}, {invite}')
print(f'{number} -> {expected_uri} ({trunk}, {selector})')
PY
done | tee "$out/routes.txt"
python3 "$compiler" "$out/profile.json" --simulate pbx 8999 > "$out/8999.json"
cd -- "$out"
python3 - "$repo" <<'PY'
from pathlib import Path
import json
import sys

if json.loads(Path('8999.json').read_text())['selected'] is not None:
    raise SystemExit('Simulation selected an unconfigured number')
invite = (Path(sys.argv[1]) / 'lab/sipp/p0-uac.xml').read_text().split('</send>', 1)[0] + '</send>'
for code, number in ((403, '7100'), (404, '8999')):
    scenario = invite.replace('7000', number)
    Path(f'negative-{code}.xml').write_text(scenario + f'<recv response="{code}" timeout="3000"/>\n</scenario>\n')
PY
tcpdump --immediate-mode -ni lo -U -s0 -w denied.pcap 'udp port 5060' > denied-capture.log 2>&1 &
capture=$!
sleep .25
kill -0 "$capture"
for case in 403:40 404:10; do
    IFS=: read -r code octet <<< "$case"
    sipp 192.168.56.20:5060 -sf "negative-$code.xml" -i "192.168.56.$octet" -p 5060 \
        -m 1 -l 1 -trace_msg -timeout 7s -timeout_error > "negative-$code.log" 2>&1
done
kill -TERM "$capture"
wait "$capture"
capture=
tshark -r denied.pcap -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
    -T fields -e sip.r-uri > denied-egress.txt
[[ ! -s denied-egress.txt ]]
echo 'PASS: 403 and 404 with no outbound INVITE' | tee -a routes.txt
