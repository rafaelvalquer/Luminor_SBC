#!/bin/bash
set -euo pipefail
umask 077
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" &&
   -z $(ip route show default) && -z $(ip -6 route show default) ]]
calls=$1 cps=$2 window=$3 device=$4
[[ $device =~ ^lw[a-f0-9]{12}$ ]]
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
tools="$root/lab/performance"
limits=$(python3 -B "$tools/hold_plan.py" load "$calls" "$cps" "$window")
read -r hold media timeout_s <<< "$limits"
sed "s/5500/$((hold*1000))/" p0-uac.xml > hold-uac.xml
sed "s/12000/$(((hold+20)*1000))/" p0-uas.xml > hold-uas.xml
python3 -B "$tools/hold_rtp.py" generate "$media"

capture=
callee=
sampler=
cleanup() {
    for pid in "$callee" "$capture" "$sampler"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' TERM INT HUP
tcpdump -B 16384 -ni "$device" -w hold.pcap udp > capture.log 2>&1 &
capture=$!
for ((attempt=0; attempt<30; attempt++)); do
    if grep -q 'listening on' capture.log; then break; fi
    sleep .1
done
grep -q 'listening on' capture.log
python3 -B "$tools/hold_sampler.py" samples.jsonl &
sampler=$!
sipp -sf hold-uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
    -min_rtp_port 22000 -max_rtp_port 22199 -m "$calls" -l "$calls" \
    -timeout "${timeout_s}s" -timeout_error -trace_stat -stf uas.csv > uas.log 2>&1 &
callee=$!
for ((attempt=0; attempt<30; attempt++)); do
    if ss -H -lun 'sport = :5060' | grep -Fq '192.168.56.30:5060'; then break; fi
    kill -0 "$callee"
    sleep .1
done
ss -H -lun 'sport = :5060' | grep -Fq '192.168.56.30:5060'
uac_status=0 uas_status=0 capture_status=0
sipp 192.168.56.20:5060 -sf hold-uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
    -min_rtp_port 21000 -max_rtp_port 21199 -r "$cps" -rp 1000 -m "$calls" -l "$calls" \
    -timeout "${timeout_s}s" -timeout_error -trace_stat -stf uac.csv > uac.log 2>&1 || uac_status=$?
wait "$callee" || uas_status=$?
callee=
# Deixe a última resposta BYE sair do buffer de captura antes de encerrar.
sleep 1
kill -TERM "$capture" && wait "$capture" || capture_status=$?
capture=
kill -TERM "$sampler"
wait "$sampler"
sampler=
sip_status=0 rtp_status=0 metrics_status=1
tcpdump -nr hold.pcap -w hold-sip.pcap 'udp port 5060' > sip-capture.log 2>&1 || sip_status=$?
if ((sip_status == 0)); then
    python3 -B "$tools/hold_sip.py" hold-sip.pcap --calls "$calls" --window "$window" --leg both \
        > sip.json || sip_status=$?
fi
sip_window=()
if ((sip_status == 0)); then
    sip_window=(--sip sip.json)
    metrics_status=0
    python3 -B "$tools/hold_metrics.py" samples.jsonl --sip sip.json > metrics.json || metrics_status=$?
fi
analysis_started=$SECONDS
python3 -B "$tools/hold_rtp.py" inspect hold.pcap --calls "$calls" --seconds "$media" "${sip_window[@]}" \
    > rtp.json || rtp_status=$?
python3 - "$calls" "$cps" "$window" "$media" "$uac_status" "$uas_status" "$capture_status" "$sip_status" "$rtp_status" "$metrics_status" "$((SECONDS - analysis_started))" <<'PY'
import json
from hashlib import file_digest
from pathlib import Path
import sys

calls, caps, window, media, uac, uas, capture, sip, rtp, metrics, analysis_s = map(int, sys.argv[1:])
with Path("capture.log").open() as log:
    complete = any(line.strip() == "0 packets dropped by kernel" for line in log)
sip_data = json.loads(Path("sip.json").read_text()) if sip == 0 else None
rtp_data = json.loads(Path("rtp.json").read_text()) if rtp == 0 else None
with Path("samples.jsonl").open("rb") as file:
    sampler_hash = file_digest(file, "sha256").hexdigest()
print(json.dumps({"hold": {"calls": calls, "caps_configured": caps, "window_s": window, "media_s": media,
                           "uac_status": uac, "uas_status": uas, "capture_complete": complete and capture == 0,
                           "sip": sip_data, "rtp": rtp_data, "samples_sha256": sampler_hash,
                           "pcap_bytes": Path("hold.pcap").stat().st_size, "rtp_analysis_s": analysis_s,
                           "metrics": json.loads(Path("metrics.json").read_text()) if metrics == 0 else None}}))
PY
