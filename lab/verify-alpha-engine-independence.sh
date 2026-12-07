#!/usr/bin/env bash
# Run as root inside the Lightsail suite lock. Engines use an isolated namespace.
set -euo pipefail
umask 077
[[ $EUID == 0 ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new evidence directory}")
target=luminor-sbc-alpha.target
units=(luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service)
for unit in "$target" "${units[@]}"; do systemctl is-active --quiet "$unit"; done
curl -fsS --max-time 3 -o /dev/null http://127.0.0.1:8080/
mkdir -- "$out"

runner=
cleanup() {
    local status=$?
    if [[ -n $runner ]]; then
        kill -TERM "$runner" 2>/dev/null || true
        wait "$runner" 2>/dev/null || true
    fi
    if ! systemctl is-active --quiet "$target"; then
        systemctl start "$target" || status=1
    fi
    curl -fsS --retry 3 --retry-delay 1 --retry-connrefused --max-time 3 \
        -o /dev/null http://127.0.0.1:8080/ || status=1
    exit "$status"
}
trap cleanup EXIT

LUMINOR_LAB_COLLECT_BASELINE=0 LUMINOR_LAB_P1_NUMBER=7000 LUMINOR_LAB_P1_TRANSPORT=udp \
    LUMINOR_LAB_P2_DTMF=keep LUMINOR_LAB_P2_STRICT_PAYLOADS=1 LUMINOR_LAB_P2_WITHDRAW_EVENT=1 \
    LUMINOR_LAB_P2_DTMF_REINVITE_FROM=callee LUMINOR_LAB_TEST_KERNEL=0 \
    bash "$repo/lab/run-p0-isolated.sh" pcma "$out/call" >"$out/call.log" 2>&1 &
runner=$!
for ((attempt = 0; attempt < 300; attempt++)); do
    kill -0 "$runner"
    if [[ -s $out/call/sessions-active.json ]]; then break; fi
    sleep .1
done
python3 - "$out/call/sessions-active.json" <<'PY'
import json
from pathlib import Path
import sys

result = json.loads(Path(sys.argv[1]).read_text())
assert result["result"] == "ok" and len(result["calls"]) == 1
PY

bash "$repo/lab/run-with-alpha-paused.sh" timeout 25s bash -euc '
    directory=$1
    runner=$2
    shift 2
    for unit in "$@"; do
        [[ $(systemctl show --property=ActiveState --value "$unit") == inactive ]]
    done
    [[ -z $(ss -H -ltn "( sport = :8080 )") ]]
    date +%s.%N > "$directory/alpha-inactive-start.txt"
    until [[ -s "$directory/call/sessions-after.json" ]]; do
        kill -0 "$runner"
        sleep .1
    done
    for unit in "$@"; do
        [[ $(systemctl show --property=ActiveState --value "$unit") == inactive ]]
    done
    date +%s.%N > "$directory/alpha-inactive-end.txt"
' bash "$out" "$runner" "${units[@]}"

wait "$runner"
runner=
capture=$out/call/call.pcap
start=$(<"$out/alpha-inactive-start.txt")
end=$(<"$out/alpha-inactive-end.txt")
last_ack=$(tshark -n -r "$capture" -Y 'sip.Method == "ACK"' \
    -T fields -e frame.number -e frame.time_epoch | tail -1)
read -r ack_frame ack_time <<< "$last_ack"
awk -v start="$start" -v ack="$ack_time" -v end="$end" 'BEGIN {exit !(start < ack && ack < end)}'

within="frame.time_epoch >= $start && frame.time_epoch <= $end && frame.number > $ack_frame"
for endpoint in 192.168.56.10 192.168.56.30; do
    count=$(tshark -n -r "$capture" -d udp.port==21000,rtp -d udp.port==22000,rtp \
        -Y "$within && ip.src == 192.168.56.20 && ip.dst == $endpoint && rtp.p_type == 8" \
        -T fields -e frame.number | wc -l)
    [[ $count == 200 ]]
    printf 'PASS: %s received 200 PCMA packets after re-INVITE while Alpha was stopped\n' "$endpoint"
done
responses=$(tshark -n -r "$capture" -Y "$within && sip.CSeq.method == \"BYE\" && sip.Status-Code == 200" \
    -T fields -e frame.number | wc -l)
[[ $responses == 2 ]]
for unit in "$target" "${units[@]}"; do systemctl is-active --quiet "$unit"; done
echo 'PASS: BYE completed on both legs while Alpha was stopped and the target resumed'
sha256sum "$capture"
