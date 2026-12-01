#!/usr/bin/env bash
# Exercise Brazilian E.164 ingress in an isolated namespace.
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
for address in 192.168.56.{10,20,30}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
python3 - "$repo" "$out" <<'PY'
import json
from pathlib import Path
import sys

repo, out = map(Path, sys.argv[1:])
profile = json.loads((repo / 'engines/opensips/templates/p1-trunks.example.json').read_text())
profile['ingress_number_normalization'] = {'pbx': {'remove_characters': '-.()', 'e164': {
    'country': 'BR', 'local_area_code': '11', 'national_prefix': '021', 'international_prefix': '0021',
}}}
profile['number_profiles'] = {'national': {'strip': 2, 'prepend': ''}}
profile['routes'] = [
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': prefix} for prefix in ('55', '44', '0800', '0300')
] + [
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '190'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '12025550123'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '552132451234', 'number_profile': 'national'},
]
(out / 'profile.json').write_text(json.dumps(profile))
profile['ingress_number_normalization']['pbx']['e164']['local_area_code'] = '00'
(out / 'bad-area.json').write_text(json.dumps(profile))
PY
compiler="$repo/engines/opensips/compile-trunks.py"
if python3 "$compiler" "$out/bad-area.json" --out "$out/invalid.cfg" > "$out/bad-area.log" 2>&1; then exit 1; fi
grep -F 'invalid Brazilian e164 local_area_code' "$out/bad-area.log"
python3 "$compiler" "$out/profile.json" --out "$out/config/e164.cfg"
mv "$out/config/e164.cfg" "$out/config/opensips.cfg"
module=$(find /usr/lib -name b2b_logic.so -print -quit)
engine= capture=
cleanup() {
    for pid in "$capture" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" --module-dir "${LUMINOR_LAB_MODULE_DIR:-${module%/*}}" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
for ((i=0; i<80; i++)); do
    kill -0 "$engine"
    if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'
for case in '(11)3245-1234|+551132451234|+551132451234' '+55(11)93245-1234|+5511932451234|+5511932451234' \
    '93245-1234|+5511932451234|+5511932451234' '0211132451234|+551132451234|+551132451234' \
    '551132451234|+551132451234|+551132451234' '0021442079460958|+442079460958|+442079460958' \
    '+12025550123|+12025550123|+12025550123' '+552132451234|+552132451234|2132451234' \
    '190||190' '08001234567||08001234567' '03001234567||03001234567'; do
    IFS='|' read -r number canonical expected <<< "$case"
    python3 "$compiler" "$out/profile.json" --simulate pbx "$number" > "$out/$number.json"
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/$number" 192.168.56.20 "$number" 192.168.56.30
    tshark -r "$out/$number/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
        -T fields -e sip.r-uri | sort -u > "$out/$number/invite.txt"
    python3 - "$out" "$number" "$canonical" "$expected" <<'PY'
import json
from pathlib import Path
import sys

out, number, canonical, expected = sys.argv[1:]
out = Path(out)
result = json.loads((out / f'{number}.json').read_text())
uri = f'sip:{expected}@192.168.56.30:5060'
assert result['original_number'] == number
assert result['ingress_normalization']['e164'] == (canonical or None)
assert result['normalized_number'] == expected and result['selected']['uri'] == uri
assert (out / number / 'invite.txt').read_text().splitlines() == [uri]
print(f'{number} -> {uri}')
PY
done | tee "$out/routes.txt"
tcpdump --immediate-mode -ni lo -U -s0 -w "$out/denied.pcap" 'udp port 5060' > "$out/denied-capture.log" 2>&1 &
capture=$!
sleep .25
kill -0 "$capture"
for number in 001 +553012345678 +1234567890123456; do
    if python3 "$compiler" "$out/profile.json" --simulate pbx "$number" > "$out/$number-error.log" 2>&1; then exit 1; fi
    scenario="$out/$number-denied.xml"
    sed -n "s/7000/$number/g; p; /<\/send>/q" "$repo/lab/sipp/p0-uac.xml" > "$scenario"
    printf '%s\n' '<recv response="400" timeout="3000"/>' '</scenario>' >> "$scenario"
    sipp 192.168.56.20:5060 -sf "$scenario" -i 192.168.56.10 -p 5060 -m 1 -l 1 \
        -timeout 7s -timeout_error > "$out/$number-sipp.log" 2>&1
done
kill -TERM "$capture"
wait "$capture"
capture=
tshark -r "$out/denied.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
    -T fields -e sip.r-uri > "$out/denied-egress.txt"
[[ ! -s $out/denied-egress.txt ]]
echo 'PASS: invalid E.164 inputs returned 400 with no outbound INVITE'
