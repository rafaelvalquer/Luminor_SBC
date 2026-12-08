#!/usr/bin/env bash
# Compare the pinned variants in a disposable loopback-only Linux namespace.
set -euo pipefail
[[ $# == 4 || $# == 5 ]] || { echo "Usage: $0 ARCHIVE SHA256SUMS OPENSIPS_MODULES NEW_OUTPUT [PCMA|PCMU]" >&2; exit 2; }
codec=${5:-PCMA}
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
    opensips -C -f opensips.cfg > parser.log 2>&1

    LD_PRELOAD="$release/$variant/lib/libbcg729.so.0" rtpengine --config-file=none --foreground --log-stderr \
        --interface=192.168.56.20 --listen-ng="127.0.0.1:$ng" --table=-1 --delete-delay=0 \
        --port-min="$rtp_min" --port-max="$((rtp_min + 99))" > rtpengine.log 2>&1 &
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
    tcpdump --immediate-mode -i lo -U -w call.pcap 'udp' > tcpdump.log 2>&1 &
    capture=$!
    pids+=("$capture")
    sipp -sf "$repo/lab/sipp/p0-uas-g729.xml" -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
        -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -timeout 25s -timeout_error > uas.log 2>&1 &
    uas=$!
    pids+=("$uas")
    sleep .7
    kill -0 "$sip" "$uas" "$capture"
    sipp 192.168.56.20:5060 -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -timeout 25s -timeout_error > uac.log 2>&1 &
    uac=$!
    pids+=("$uac")
    sleep 2.5
    sample "$ng" > during.json
    wait "$uac"
    wait "$uas"
    sample "$ng" > after.json
    python3 -B - "$ng" <<'PY'
import sys
from rtpengine_ng import exchange

reply = exchange({"command": "list", "limit": 10}, port=int(sys.argv[1]))
assert reply.get("result") == "ok" and reply.get("calls") == [], reply
PY
    kill -INT "$capture"
    wait "$capture"
    kill -TERM "$sip" "$media"
    wait "$sip" "$media" || true
    pids=()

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

cmp "$out/reference/received.g729" "$out/optimized/received.g729"
cmp "$out/reference/received.g711" "$out/optimized/received.g711"
printf 'PASS: %s and G.729 outputs match across both variants\n' "$codec"
