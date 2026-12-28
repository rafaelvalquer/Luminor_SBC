#!/bin/bash
set -euo pipefail
umask 077
duration=${1:?pass pilot duration or 259200}
[[ $duration == 60 || $duration == 259200 ]]
bench=$(cd -- "$(dirname -- "$0")" && pwd -P)
fixtures=${SOAK_FIXTURES:-/fixtures}
sip_input=${SOAK_SIP_INPUT:-/sip-input}
calls=$((duration*4))
cd /evidence
[[ ! -e run-exit-code.txt && ! -e started-utc.txt ]]
pids=()
capture= watcher=
active_jobs() {
    LC_ALL=C jobs -l | awk '$3 == "Running" || $3 == "Stopped" {print $2}'
}
cleanup() {
    local pid active
    active=$'\n'$(active_jobs)$'\n'
    for pid in "$watcher" "${pids[@]}" "$capture"; do
        if [[ $pid && $active == *$'\n'"$pid"$'\n'* ]]; then
            kill -TERM "$pid" 2>/dev/null && kill -CONT "$pid" 2>/dev/null || true
        fi
    done
    for pid in "$watcher" "${pids[@]}" "$capture"; do
        if [[ $pid ]]; then wait "$pid" || true; fi
    done
}
trap 'exit 124' TERM INT
trap 'status=$?; trap "" USR1; cleanup; printf "%s\n" "$status" > run-exit-code.tmp; mv -f run-exit-code.tmp run-exit-code.txt' EXIT
sbc_failure=
if [[ ${SOAK_SBC_RESULTS:-} ]]; then
    sbc_failure=$SOAK_SBC_RESULTS/sbc-failed.exit
    [[ -r $SOAK_SBC_RESULTS/sbc-ready && ! -e $sbc_failure ]]
fi
topology=$(python3 "$bench/soak_topology.py")
read -r sbc_ip uac_ip bridge_uas_ip transcode_uas_ip <<< "$topology"
iface=${SOAK_GENERATOR_INTERFACE:-eth0}
mkdir -p bridge transcode
for address in "$bridge_uas_ip" "$transcode_uas_ip"; do
    if [[ ${SOAK_UAS_PRECONFIGURED:-0} == 1 ]]; then
        ip -o -4 addr show dev "$iface" | awk -v address="$address" '
            { split($4, ip, "/"); if (ip[1] == address) found = 1 }
            END { exit !found }'
    else
        ip addr add "$address/32" dev "$iface"
    fi
done
sed 's/5500/3600/' "$sip_input/p0-uac.xml" > bridge/uac.xml
sed -e 's/5500/3600/' -e 's/7000/7001/g' "$sip_input/p0-uac.xml" > transcode/uac.xml
cp "$sip_input/p0-uas.xml" bridge/uas.xml
cp "$sip_input/p0-uas-g729.xml" transcode/uas.xml
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=440:sample_rate=8000:duration=2 -f alaw bridge/uac.alaw
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=880:sample_rate=8000:duration=2 -f alaw bridge/uas.alaw
cp bridge/uac.alaw transcode/uac.alaw
cp "$fixtures/uas.g729" transcode/uas.g729
if [[ $duration == 60 ]]; then
    tcpdump -B 16384 -ni "$iface" -w mixed.pcap udp >capture.log 2>&1 &
    capture=$!
    for ((i=0; i<30; i++)); do
        if grep -q 'listening on' capture.log; then break; fi
        sleep .1
    done
    grep -q 'listening on' capture.log
fi
collect_sipp_exits() {
    local active index pid
    # Bash retains the exit status for wait PID after the job stops being active.
    active=$'\n'$(active_jobs)$'\n'
    for index in "${!pids[@]}"; do
        pid=${pids[index]}
        if [[ $active == *$'\n'"$pid"$'\n'* ]]; then continue; fi
        unset 'pids[index]'
        wait "$pid" || exit "$?"
    done
}
# All four SIPp processes run headless, including during the 72-hour soak.
options=(-nostdin -m "$calls" -l 24 -timeout "$((duration+25))s" -timeout_error -trace_stat -fd 10)
(cd bridge; exec sipp -sf uas.xml -i "$bridge_uas_ip" -p 5060 -mi "$bridge_uas_ip" -min_rtp_port 32000 -max_rtp_port 32999 "${options[@]}" -stf uas.csv) >bridge/uas.log 2>&1 & pids+=("$!")
(cd transcode; exec sipp -sf uas.xml -i "$transcode_uas_ip" -p 5060 -mi "$transcode_uas_ip" -min_rtp_port 34000 -max_rtp_port 34999 "${options[@]}" -stf uas.csv) >transcode/uas.log 2>&1 & pids+=("$!")
sleep .4
if [[ -n $sbc_failure && -f $sbc_failure ]]; then exit 75; fi
collect_sipp_exits
(cd bridge; exec sipp "$sbc_ip:5060" -sf uac.xml -i "$uac_ip" -p 5060 -mi "$uac_ip" -min_rtp_port 31000 -max_rtp_port 31999 -r 4 -rp 1000 "${options[@]}" -stf uac.csv) >bridge/uac.log 2>&1 & pids+=("$!")
(cd transcode; exec sipp "$sbc_ip:5060" -sf uac.xml -i "$uac_ip" -p 5061 -mi "$uac_ip" -min_rtp_port 33000 -max_rtp_port 33999 -r 4 -rp 1000 "${options[@]}" -stf uac.csv) >transcode/uac.log 2>&1 & pids+=("$!")
date -u +%FT%TZ > started-utc.txt
if [[ $sbc_failure ]]; then
    trap 'exit 75' USR1
    supervisor=$BASHPID
    (
        trap 'exit 0' TERM
        while [[ ! -f $sbc_failure ]]; do sleep 1; done
        kill -USR1 "$supervisor"
    ) &
    watcher=$!
fi
while (("${#pids[@]}")); do
    collect_sipp_exits
    if (("${#pids[@]}")); then sleep 1; fi
done
date -u +%FT%TZ > ended-utc.txt
if [[ $capture ]]; then
    sleep .4
    kill -INT "$capture"
    wait "$capture"
    capture=
    grep -Fxq '0 packets dropped by kernel' capture.log
    sha256sum mixed.pcap > mixed.pcap.sha256
fi
python3 "$bench/docker-mixed-summary.py" "$calls"
