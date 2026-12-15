#!/usr/bin/env bash
# Generate two private SIPp streams for the mixed CDR regression.
set -euo pipefail
umask 077

duration=${1:?seconds per class}
tone=${2:?path to the verified raw G.729 fixture}
output=${3:?new evidence directory}
[[ $duration =~ ^[0-9]{2,3}$ && $duration -ge 10 && $duration -le 300 ]]
here=$(cd -- "$(dirname -- "$0")" && pwd)
sip="$here/sipp"
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip -o -4 addr show dev eth0 | grep -Fq '192.168.57.10/24'
ip addr add 192.168.57.11/32 dev eth0
ip addr add 192.168.57.30/32 dev eth0
ip addr add 192.168.57.31/32 dev eth0
mkdir -- "$output"
cd -- "$output"
mkdir bridge transcode
sed 's/5500/3600/' "$sip/p0-uac.xml" > bridge/uac.xml
sed -e 's/5500/3600/' -e 's/7000/7001/g' "$sip/p0-uac.xml" > transcode/uac.xml
cp -- "$sip/p0-uas.xml" bridge/uas.xml
cp -- "$sip/p0-uas-g729.xml" transcode/uas.xml
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=440:sample_rate=8000:duration=2 -f alaw bridge/uac.alaw
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=880:sample_rate=8000:duration=2 -f alaw bridge/uas.alaw
cp -- bridge/uac.alaw transcode/uac.alaw
cp -- "$tone" transcode/uas.g729

pids=()
legs=()
capture=
cleanup() {
    for pid in "${pids[@]}" "$capture"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' TERM INT
tcpdump -B 16384 -ni eth0 -w mixed.pcap udp >capture.log 2>&1 &
capture=$!
for ((i=0; i<30; i++)); do
    if grep -q 'listening on' capture.log; then break; fi
    sleep .1
done
grep -q 'listening on' capture.log

calls=$((duration*4))
options=(-m "$calls" -l 24 -timeout "$((duration+25))s" -timeout_error -trace_stat -fd 10)
start_leg() {
    local scenario=$1 leg=$2 address=$3 port=$4
    shift 4
    (cd "$scenario"; exec sipp "$@" -sf "$leg.xml" -i "$address" -p 5060 -mi "$address" \
        -min_rtp_port "$port" -max_rtp_port "$((port+999))" "${options[@]}" -stf "$leg.csv") \
        >"$scenario/$leg.log" 2>&1 &
    pids+=("$!")
    legs+=("$scenario/$leg")
}
start_leg bridge uas 192.168.57.30 32000
start_leg transcode uas 192.168.57.31 34000
uas_ready() {
    local sip_sockets
    sip_sockets=$(ss -Hlun 'sport = :5060')
    [[ $sip_sockets == *'192.168.57.30:5060'* && $sip_sockets == *'192.168.57.31:5060'* ]]
}
for ((i=0; i<50; i++)); do
    kill -0 "${pids[@]}"
    if uas_ready; then break; fi
    sleep .1
done
uas_ready
date -u +%FT%TZ > started-utc.txt
start_leg bridge uac 192.168.57.10 31000 192.168.57.20:5060 -r 4 -rp 1000
start_leg transcode uac 192.168.57.11 33000 192.168.57.20:5060 -r 4 -rp 1000
failed=0
for index in "${!pids[@]}"; do
    status=0
    wait "${pids[index]}" || status=$?
    printf '%s\t%d\n' "${legs[index]}" "$status" | tee -a sipp-exits.tsv
    if ((status != 0)); then failed=1; fi
done
pids=()
date -u +%FT%TZ > ended-utc.txt
sleep .4
kill -INT "$capture"
wait "$capture"
capture=
grep -Fxq '0 packets dropped by kernel' capture.log
[[ $failed == 0 ]]
python3 -B "$here/verify-mixed-cdr-rtp.py" "$calls"
