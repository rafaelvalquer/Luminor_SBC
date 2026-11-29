#!/usr/bin/env bash
# Run a functional call without attaching the lab to a host network interface.
set -euo pipefail

mode=${1:?use pcma or g729}
out=${2:?use a new evidence directory}
[[ $mode == pcma || $mode == g729 ]] || exit 2
number=${LUMINOR_LAB_P1_NUMBER:-7000}
uas_ip=192.168.56.30
if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    [[ $mode == pcma && ( $number == 7000 || $number == 7001 ) ]] || exit 2
    if [[ $number == 7001 ]]; then uas_ip=192.168.56.31; fi
fi
out=$(realpath -m -- "$out")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
if [[ ${3:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$mode" "$out" --inside
fi
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]] ||
   [[ $(ip -o link show | wc -l) != 1 ]]; then
    echo 'Lab requires a new namespace containing only loopback' >&2
    exit 1
fi
cd -- "$repo"
mkdir -m 0700 -- "$out"
for address in 192.168.56.10 192.168.56.20 "$uas_ip" 192.168.56.40; do
    ip address add "$address/32" dev lo
done
ip link set lo up
ip -brief address > "$out/interfaces.txt"
ip route show default > "$out/default-route.txt"
[[ ! -s "$out/default-route.txt" ]]
module=$(find /usr/lib -name b2b_logic.so -print -quit)
[[ -n $module ]]
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas "$uas_ip" \
    --media "$mode" --out "$out/config"
cp lab/sipp/p0-*.xml "$out/"
if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    python3 engines/opensips/compile-trunks.py engines/opensips/templates/p1-trunks.example.json \
        --out "$out/config/opensips-p1.cfg"
    mv "$out/config/opensips-p1.cfg" "$out/config/opensips.cfg"
    sed -i "s/7000/$number/g" "$out/p0-uac.xml" "$out/p0-uas.xml"
fi
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw "$out/uac.alaw"
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw "$out/uas.alaw"
uas=p0-uas.xml
if [[ $mode == g729 ]]; then
    cc -Wall -Wextra -O2 lab/sipp/make-g729-tone.c -o "$out/make-tone" -lbcg729 -lm
    "$out/make-tone" > "$out/uas.g729"
    uas=p0-uas-g729.xml
fi
pids=()
cleanup() {
    if ((${#pids[@]})); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
python3 -u lab/run-p0-sbc.py --config-dir "$out/config" --module-dir "${module%/*}" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
pids+=("$engine")
for ((attempt=0; attempt<70; attempt++)); do
    kill -0 "$engine"
    if ss -H -lun | grep -q '192.168.56.20:5060'; then break; fi
    sleep .25
done
ss -H -lun | grep -q '192.168.56.20:5060'
python3 lab/rtpengine_ng.py list > "$out/sessions-before.json"
if [[ $mode == pcma ]]; then
    python3 lab/collect-p0.py --out "$out/baseline-idle" --scenario idle --count 6
fi
tcpdump --immediate-mode -ni lo -U -s 0 -w "$out/call.pcap" udp > "$out/tcpdump.log" 2>&1 &
capture=$!
pids+=("$capture")
cd -- "$out"
sipp -sf "$uas" -i "$uas_ip" -p 5060 -mi "$uas_ip" \
    -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -trace_err \
    -timeout 30s -timeout_error > uas.log 2>&1 &
receiver=$!
pids+=("$receiver")
sleep .5
if [[ $mode == pcma ]]; then
    python3 "$repo/lab/collect-p0.py" --out "$out/baseline-pcma" --scenario pcma-1call --count 8 &
    baseline=$!
    pids+=("$baseline")
    for ((attempt=0; attempt<50; attempt++)); do
        kill -0 "$baseline"
        if grep -qs '^sampling_started' baseline-pcma/run.txt; then break; fi
        sleep .1
    done
    grep -q '^sampling_started' baseline-pcma/run.txt
fi
sipp 192.168.56.20:5060 -sf p0-uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
    -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
    -timeout 30s -timeout_error > uac.log 2>&1 &
caller=$!
pids+=("$caller")
sleep 2
python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json
wait "$caller"
wait "$receiver"
python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json
sleep .25
kill -TERM "$capture"
wait "$capture"
if [[ $mode == pcma ]]; then
    wait "$baseline"
    tcpdump --immediate-mode -ni lo -U -s 0 -w acl.pcap 'udp port 5060' > acl-tcpdump.log 2>&1 &
    acl_capture=$!
    pids+=("$acl_capture")
    sleep .25
    python3 - "$number" <<'PY'
from pathlib import Path
import sys

invite = Path('p0-uac.xml').read_text().split('</send>', 1)[0] + '</send>'
for code, number in ((403, sys.argv[1]), (404, '7999')):
    scenario = invite.replace(sys.argv[1], number)
    Path(f'acl-{code}.xml').write_text(scenario + f'<recv response="{code}" timeout="3000"/>\n</scenario>\n')
PY
    for code in 403 404; do
        address=192.168.56.10
        if [[ $code == 403 ]]; then address=192.168.56.40; fi
        sipp 192.168.56.20:5060 -sf "acl-$code.xml" -i "$address" -p 5060 -mi "$address" \
            -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
            -timeout 7s -timeout_error > "acl-$code.log" 2>&1
    done
    sleep .25
    kill -TERM "$acl_capture"
    wait "$acl_capture"
fi
python3 "$repo/lab/sipp/check-sip-dialogs.py" call.pcap --uas "$uas_ip" | tee dialogs.txt
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uac.wav --endpoint 192.168.56.10 --port 21000 | tee extract-uac.txt
if [[ $mode == pcma ]]; then
    python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uas.wav --endpoint "$uas_ip" --port 22000 | tee extract-uas.txt
else
    tshark -r call.pcap -d udp.port==22000,rtp \
        -Y 'ip.src == 192.168.56.20 && ip.dst == 192.168.56.30 && udp.dstport == 22000 && rtp.p_type == 18' \
        -T fields -e rtp.payload |
        python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read().replace(":", "")))' > received-uas.g729
    ffmpeg -v error -f g729 -i received-uas.g729 -c:a pcm_s16le received-uas.wav
fi
python3 "$repo/lab/sipp/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
if [[ $mode == pcma ]]; then
    tshark -r acl.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID | sort -u > acl-egress-invites.txt
    [[ ! -s acl-egress-invites.txt ]]
fi
