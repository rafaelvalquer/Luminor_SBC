#!/usr/bin/env bash
# Compare the pinned variants in a disposable loopback-only Linux namespace.
set -euo pipefail
[[ $# == 4 || $# == 5 ]] || { echo "Usage: $0 ARCHIVE SHA256SUMS OPENSIPS_MODULES NEW_OUTPUT [PCMA|PCMU]" >&2; exit 2; }
codec=${5:-PCMA}
transactions=${LUMINOR_LAB_CODEC_TRANSACTIONS:-off}
# Use the pre-confirmation RTPengine candidate for unconfirmed.
reject_offer=false
case "$transactions" in
    off|bodyful|bodyless|denied) ;;
    disabled|unconfirmed|multi) reject_offer=true ;;
    *) echo "Expected codec transactions off, bodyful, bodyless, denied, disabled, unconfirmed or multi" >&2; exit 2 ;;
esac
case "$codec" in
    PCMA) format=alaw; payload_type=8 ;;
    PCMU) format=mulaw; payload_type=0 ;;
    *) echo "Expected PCMA or PCMU, got $codec" >&2; exit 2 ;;
esac
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
archive=$(realpath -e -- "$1")
sums=$(realpath -e -- "$2")
modules=$(realpath -e -- "$3")
out=$(realpath -m -- "$4")
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
mkdir -m 0700 -- "$out"
export PYTHONPATH="$repo/lab" PYTHONDONTWRITEBYTECODE=1
ip link set lo up
for suffix in 10 20 30; do ip addr add "192.168.56.$suffix/32" dev lo; done

python3 -B "$repo/installer/verify-transcoding-rc2.py" --install "$archive" "$sums" > "$out/install.json"
release=/opt/luminor/transcoding-engine/1.0.0-rc.2
cc -Wall -Wextra -O2 -I"$release/reference/include" "$repo/lab/sipp/make-g729-tone.c" \
    "$release/reference/lib/libbcg729.so.0" -Wl,-rpath,"$release/reference/lib" -lm -o "$out/make-tone"
"$out/make-tone" > "$out/source.g729"
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f "$format" "$out/source.g711"

pids=()
cleanup() {
    if (("${#pids[@]}")); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT

sample() {
    python3 -B - "$1" <<'PY'
import json
import sys
from rtpengine_ng import exchange

reply = exchange({"command": "statistics"}, port=int(sys.argv[1]))
if reply.get("result") != "ok":
    raise SystemExit("RTPengine did not return statistics")
print(json.dumps(reply["statistics"]["transcoders"], indent=2))
PY
}

extract_rtp() {
    local address=$1 port=$2 payload=$3 size=$4
    tshark -n -r call.pcap -d "udp.port==$port,rtp" \
        -Y "ip.src == 192.168.56.20 && ip.dst == $address && udp.dstport == $port && rtp.p_type == $payload" \
        -T fields -e rtp.ssrc -e rtp.seq -e rtp.timestamp -e rtp.payload |
        python3 -c '
import sys

size = int(sys.argv[1])
packets = [line.strip().split("\t") for line in sys.stdin]
if len(packets) != 200:
    raise SystemExit(f"Expected 200 RTP packets, got {len(packets)}")
first_ssrc, first_sequence, first_timestamp, _ = packets[0]
for index, (ssrc, sequence, timestamp, payload) in enumerate(packets):
    frames = bytes.fromhex(payload.replace(":", ""))
    if (ssrc != first_ssrc or int(sequence) != (int(first_sequence) + index) % 2**16
            or int(timestamp) != (int(first_timestamp) + index * 160) % 2**32
            or len(frames) != size):
        raise SystemExit(f"Invalid RTP packet at capture index {index}")
    sys.stdout.buffer.write(frames)
' "$size"
}

for variant in reference optimized; do
    engine=standard
    ng=22230
    rtp_min=30000
    if [[ $variant == optimized ]]; then
        engine=luminor_optimized
        ng=22231
        rtp_min=30100
    fi
    dir="$out/$variant"
    mkdir -- "$dir"
    cd -- "$dir"
    cp "$out/source.g729" uas.g729
    cp "$out/source.g711" "uac.$format"
    sed -e "s/PCMA/$codec/g" \
        -e "s/RTP\/AVP 8/RTP\/AVP $payload_type/" \
        -e "s/rtpmap:8 /rtpmap:$payload_type /" \
        -e "s/uac\.alaw,1,8/uac.$format,1,$payload_type,$codec\/8000/" \
        "$repo/lab/sipp/p0-uac.xml" > uac.xml
    python3 -B - "$repo" "$engine" <<'PY'
import json
from pathlib import Path
import sys

example = Path(sys.argv[1]) / "engines/opensips/templates/p1-trunks.example.json"
profile = json.loads(example.read_text())
profile["routes"] = [{**profile["routes"][0], "media_profile": "voz"}]
profile["media_profiles"] = {"voz": {"caller": "rtp", "callee": "rtp", "transcoding_engine": sys.argv[2]}}
Path("profile.json").write_text(json.dumps(profile))
PY
    python3 -B "$repo/engines/opensips/compile-trunks.py" profile.json --rc2-affinity --out opensips.cfg
    # Use the same explicit G.729 offer policy as the P0 end-to-end fixture.
    sed -i -e "1i mpath=\"$modules/\"" \
        -e '/^    \$var(rc2_set) = "43";/i\    $rtp_relay = "replace-origin replace-session-connection codec-mask-'"$codec"' codec-transcode-G729";' \
        opensips.cfg
    media_options=()
    uas_scenario="$repo/lab/sipp/p0-uas-g729.xml"
    if [[ $transactions != off ]]; then
        sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_transactions", 1)' opensips.cfg
    fi
    if $reject_offer; then
        if [[ $transactions == multi ]]; then
            sed -i "s|udp:127.0.0.1:$ng\"|udp:127.0.0.1:$ng udp:127.0.0.1:22999\"|" opensips.cfg
        fi
        sed -i -e 's/<recv response="200" rrs="true" timeout="10000"\//<recv response="503" timeout="10000"\//' \
            -e 's/ACK \[next_url\]/ACK sip:7000@[remote_ip]:[remote_port]/' \
            -e '/  <nop>/,$d' uac.xml
        printf '</scenario>\n' >> uac.xml
    elif [[ $transactions != off ]]; then
        limits=1,1,1,1
        if [[ $transactions == denied ]]; then
            limits=0,0,1,1
        else
            sed -i '/<recv response="200" rrs=/i\  <recv response="183" timeout="5000"/>' uac.xml
        fi
        media_options+=("--codec-direction-limits=$limits")
        python3 -B - "$uas_scenario" "$transactions" <<'PY'
from pathlib import Path
import sys

original = Path(sys.argv[1]).read_text()
mode = sys.argv[2]
start = original.index('  <send retrans="500"><![CDATA[')
end = original.index('  <recv request="ACK"', start)
final = original[start:end]
provisional = final.replace(' retrans="500"', '', 1).replace('200 OK', '183 Session Progress', 1)
if mode == 'bodyless':
    final = final.split('Content-Type: ', 1)[0] + 'Content-Length: 0\n\n  ]]></send>\n'
tail = original[end:]
if mode == 'denied':
    final = final.replace('200 OK', '486 Busy Here', 1).split('Content-Type: ', 1)[0]
    final += 'Content-Length: 0\n\n  ]]></send>\n'
    tail = tail[:tail.index('  <nop>')] + '</scenario>\n'
    uac = Path('uac.xml').read_text().replace(
        '<recv response="200" rrs="true" timeout="10000"/>',
        '<recv response="183" timeout="5000"/>\n  <recv response="486" timeout="10000"/>',
    )
    uac = uac.replace('[next_url]', 'sip:7000@[remote_ip]:[remote_port]', 1)
    Path('uac.xml').write_text(uac[:uac.index('  <nop>')] + '</scenario>\n')
Path('uas.xml').write_text(original[:start] + provisional + '  <pause milliseconds="250"/>\n' + final + tail)
PY
        uas_scenario="$dir/uas.xml"
    fi
    if [[ $transactions == denied ]] || $reject_offer; then
        # ACK for a non-2xx final response reuses the INVITE transaction branch.
        sed -i 's/;branch=\[branch\]/;branch=z9hG4bK-luminor-[call_number]/' uac.xml
    fi
    opensips -C -f opensips.cfg > parser.log 2>&1

    LD_PRELOAD="$release/$variant/lib/libbcg729.so.0" rtpengine --config-file=none --foreground --log-stderr \
        --interface=192.168.56.20 --listen-ng="127.0.0.1:$ng" --table=-1 --delete-delay=0 \
        --port-min="$rtp_min" --port-max="$((rtp_min + 99))" "${media_options[@]}" > rtpengine.log 2>&1 &
    media=$!
    pids+=("$media")
    for ((tries=0; tries<35; tries++)); do
        kill -0 "$media"
        if sample "$ng" > before.json 2>/dev/null; then break; fi
        sleep .1
    done
    sample "$ng" > before.json
    grep -F " $release/$variant/lib/libbcg729.so.0" "/proc/$media/maps" > library-maps.txt
    sha256sum "$release/$variant/lib/libbcg729.so.0" > library-sha256.txt
    opensips -F -f opensips.cfg > opensips.log 2>&1 &
    sip=$!
    pids+=("$sip")
    tcpdump -B 16384 -i lo -U -w call.pcap 'udp' > tcpdump.log 2>&1 &
    capture=$!
    pids+=("$capture")
    if ! $reject_offer; then
        sipp -sf "$uas_scenario" -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
            -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -timeout 25s -timeout_error > uas.log 2>&1 &
        uas=$!
        pids+=("$uas")
    fi
    sleep .7
    kill -0 "${pids[@]}"
    sipp 192.168.56.20:5060 -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -timeout 25s -timeout_error > uac.log 2>&1 &
    uac=$!
    pids+=("$uac")
    sleep 2.5
    sample "$ng" > during.json
    wait "$uac"
    if ! $reject_offer; then
        wait "$uas"
    fi
    sample "$ng" > after.json
    python3 -B - "$ng" <<'PY'
import sys
from rtpengine_ng import exchange

reply = exchange({"command": "list", "limit": 10}, port=int(sys.argv[1]))
assert reply.get("result") == "ok" and reply.get("calls") == [], reply
PY
    kill -INT "$capture"
    wait "$capture"
    tshark -n -r call.pcap -Y "udp.port == $ng" -T fields -e udp.srcport -e udp.payload |
        python3 -c '
import json
import re
import sys

mode = sys.argv[1]
ng_port = sys.argv[2]
events = []
confirmed = []
legacy = []
for line in sys.stdin:
    source, data = line.rstrip("\n").split("\t", 1)
    payload = bytes.fromhex(data)
    generation = re.search(rb"17:codec-transactioni([1-9][0-9]*)e", payload)
    final = re.search(rb"11:codec-finali([01])e", payload)
    if source == ng_port:
        if generation and final and b"6:result2:ok" in payload:
            confirmed.append([int(generation[1]), int(final[1])])
        continue
    command = re.search(rb"7:command(?:5:offer|6:answer)", payload)
    if not command:
        continue
    operation = command.group().split(b":")[-1].decode()
    if mode == "off":
        if b"17:codec-transaction" in payload or b"11:codec-final" in payload:
            raise SystemExit("Unexpected codec transaction fields in default mode")
        legacy.append(operation)
        continue
    if not generation or not final:
        raise SystemExit("RTPengine request did not contain typed generation and final fields")
    events.append([operation, int(generation[1]), int(final[1])])
expected = [["offer", 1, 0], ["answer", 1, 0], ["answer", 1, 1]]
if mode == "denied":
    expected.pop()
elif mode in ("off", "multi"):
    expected.clear()
elif mode in ("unconfirmed", "disabled"):
    expected = expected[:1]
if events != expected:
    raise SystemExit(f"Unexpected codec transactions: {events}")
expected_confirmed = [event[1:] for event in expected]
if mode == "denied":
    expected_confirmed.pop()
elif mode in ("unconfirmed", "disabled"):
    expected_confirmed.clear()
if confirmed != expected_confirmed or (mode == "off" and legacy != ["offer", "answer"]):
    raise SystemExit(f"Unexpected NG confirmations or legacy operations: {confirmed}, {legacy}")
print(json.dumps(events))
' "$transactions" "$ng" > codec-transactions.json
    kill -TERM "$sip" "$media"
    wait "$sip" "$media" || true
    pids=()

    if [[ $transactions == denied ]]; then
        tshark -n -r call.pcap -Y 'ip.dst == 192.168.56.10 && sip.CSeq.method == "INVITE" && sip.Status-Code > 100' \
            -T fields -e sip.Status-Code -e sip.Content-Length > denied-sip.tsv
        awk -F '\t' '
            $2 != 0 || ($1 != 183 && $1 != 486) { bad = 1 }
            $1 == 183 { provisional = 1 }
            $1 == 486 { final = 1 }
            END { exit bad || !provisional || !final }
        ' denied-sip.tsv
        continue
    fi
    if $reject_offer; then
        case "$transactions" in
            disabled) reason='Codec direction admission is disabled' ;;
            unconfirmed) reason='RTPengine did not confirm codec transaction' ;;
            multi) reason='Codec transactions require a single RTPengine node per set' ;;
        esac
        grep -F "$reason" opensips.log
        tshark -n -r call.pcap -Y 'ip.dst == 192.168.56.30 && sip.Method == "INVITE"' \
            -T fields -e sip.Method > outbound-invites.txt
        [[ ! -s outbound-invites.txt ]]
        continue
    fi

    python3 -B - "$codec" <<'PY'
import json
from pathlib import Path
import sys

before, during, after = (
    json.loads(Path(f"{phase}.json").read_text()) for phase in ("before", "during", "after")
)
codec = sys.argv[1]
directions = {f"{codec}/8000 -> G729/8000": 160, f"G729/8000 -> {codec}/8000": 20}
if before or any(sorted(row["chain"] for row in rows) != sorted(directions) for rows in (during, after)):
    raise SystemExit("Unexpected transcoding chains before, during or after the call")
for row in during:
    packets = row["packets"]
    if not (row["num"] == 1 and 0 < packets <= 200 and row["bytes"] == packets * directions[row["chain"]]
            and row["samples"] == packets * 160):
        raise SystemExit(f"Unexpected active transcoder counters: {row}")
for row in after:
    if (row["num"], row["packets"], row["bytes"], row["samples"]) != (0, 200, 200 * directions[row["chain"]], 32000):
        raise SystemExit(f"Unexpected final transcoder counters: {row}")
PY

    extract_rtp 192.168.56.10 21000 "$payload_type" 160 > received.g711
    extract_rtp 192.168.56.30 22000 18 20 > received.g729
    ffmpeg -v error -f "$format" -ar 8000 -ac 1 -i received.g711 -c:a pcm_s16le uac.wav
    ffmpeg -v error -f g729 -i received.g729 -c:a pcm_s16le uas.wav
    python3 "$repo/lab/sipp/check-pcma-tones.py" uac.wav uas.wav | tee tones.txt
done

if [[ $transactions == denied ]] || $reject_offer; then
    printf 'PASS: %s %s codec transaction leaves no NG calls\n' "$codec" "$transactions"
    exit 0
fi
cmp "$out/reference/received.g729" "$out/optimized/received.g729"
cmp "$out/reference/received.g711" "$out/optimized/received.g711"
printf 'PASS: %s and G.729 outputs match across both variants\n' "$codec"
