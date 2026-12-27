#!/usr/bin/env bash
# Generate two private SIPp streams for the mixed CDR regression.
set -euo pipefail
umask 077

duration=${1:?seconds per class}
tone=${2:?path to the verified raw G.729 fixture}
output=${3:?new evidence directory}
rtp_start_delay=${4:-0}
cps=${LUMINOR_MIXED_CPS:-4}
[[ $duration =~ ^[1-9][0-9]{1,2}$ && $duration -le 300 && $cps =~ ^[1-9][0-9]{0,2}$ ]] || {
    printf 'invalid duration or CPS per class\n' >&2
    exit 2
}
# The pinned SIPp RTP worker uses select() with a fixed-size descriptor set.
(( cps <= 80 )) || {
    printf 'maximum of 80 CPS per class for the SIPp RTP descriptor budget\n' >&2
    exit 2
}
calls=$((duration * cps))
(( calls <= 1200 )) || {
    printf 'maximum of 1200 calls per class in the private RTP port range\n' >&2
    exit 2
}
[[ $rtp_start_delay =~ ^(0|[1-9][0-9]{0,2})$ && $rtp_start_delay -le 250 ]]
here=$(cd -- "$(dirname -- "$0")" && pwd)
sip="$here/sipp"
[[ -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
link=${LUMINOR_MIXED_LINK:-eth0}
endpoints=(192.168.57.10 192.168.57.11 192.168.57.30 192.168.57.31)
if [[ $link == eth0 ]]; then
    ip -o -4 addr show dev "$link" | grep -Fq '192.168.57.10/24'
    ip addr add 192.168.57.11/32 dev "$link"
    ip addr add 192.168.57.30/32 dev "$link"
    ip addr add 192.168.57.31/32 dev "$link"
else
    addresses=$(ip -o -4 addr show dev "$link")
    for address in "${endpoints[@]}"; do
        [[ $addresses == *" inet $address/"* ]] || {
            printf 'missing %s on private interface %s\n' "$address" "$link" >&2
            exit 2
        }
    done
fi
for address in "${endpoints[@]}"; do
    route=$(ip -4 route get 192.168.57.20 from "$address")
    [[ " $route " == *" dev $link "* && " $route " != *' via '* ]]
done
mkdir -- "$output"
cd -- "$output"
mkdir bridge transcode
hold=$((3600-rtp_start_delay))
sed "s/5500/$hold/" "$sip/p0-uac.xml" > bridge/uac.xml
sed -e "s/5500/$hold/" -e 's/7000/7001/g' "$sip/p0-uac.xml" > transcode/uac.xml
# A repeated 200 to INVITE can produce another ACK with a new Via branch.
# Accept it after the required ACK without advancing past the required BYE.
uas_repeated_ack='/<recv request="BYE"/i\  <recv request="ACK" optional="true" advance_state="false"/>'
sed "$uas_repeated_ack" "$sip/p0-uas.xml" > bridge/uas.xml
sed "$uas_repeated_ack" "$sip/p0-uas-g729.xml" > transcode/uas.xml
if ((rtp_start_delay)); then
    for scenario in bridge/uac.xml bridge/uas.xml transcode/uac.xml transcode/uas.xml; do
        sed -i "/<nop>.*rtp_stream/i\  <pause milliseconds=\"$rtp_start_delay\"/>" "$scenario"
    done
fi
printf '%d\n' "$rtp_start_delay" > rtp-start-delay-ms.txt
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=440:sample_rate=8000:duration=2 -f alaw bridge/uac.alaw
ffmpeg -nostdin -v error -f lavfi -i sine=frequency=880:sample_rate=8000:duration=2 -f alaw bridge/uas.alaw
cp -- bridge/uac.alaw transcode/uac.alaw
cp -- "$tone" transcode/uas.g729

pids=()
legs=()
capture=
udp_sample=
cleanup() {
    for pid in "${pids[@]}" "$capture" "$udp_sample"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' TERM INT
tcpdump -B 16384 -ni "$link" -w mixed.pcap 'udp or icmp' >capture.log 2>&1 &
capture=$!
for ((i=0; i<30; i++)); do
    if grep -q 'listening on' capture.log; then break; fi
    sleep .1
done
grep -q 'listening on' capture.log
if [[ ${LUMINOR_MIXED_UDP_OBSERVE:-0} == 1 ]]; then
    python3 -B "$here/sample-mixed-udp.py" >udp-sockets.jsonl &
    udp_sample=$!
fi

concurrent=$((5 * cps + 4))
options=(-m "$calls" -l "$concurrent" -timeout "$((duration+25))s" -timeout_error -trace_stat -fd 10)
trace_options=()
trace_scenario=${LUMINOR_MIXED_TRACE_SCENARIO:-all}
case "$trace_scenario" in
    all|bridge|transcode) ;;
    *) printf 'invalid trace scenario: %s\n' "$trace_scenario" >&2; exit 2 ;;
esac
if [[ -n ${LUMINOR_MIXED_STRACE:-} ]]; then
    [[ $LUMINOR_MIXED_STRACE == /* && -x $LUMINOR_MIXED_STRACE ]]
    trace_calls=socket,bind,getsockname,connect,close,shutdown
    if [[ ${LUMINOR_MIXED_STRACE_IO:-0} == 1 ]]; then
        trace_calls+=,sendto,recvfrom,sendmsg,recvmsg
    fi
    trace_options=("$LUMINOR_MIXED_STRACE" -D -ff -ttt -yy -s 0 -e "trace=$trace_calls")
fi
start_leg() {
    local scenario=$1 leg=$2 address=$3 port=$4
    local -a runner=(sipp)
    if (("${#trace_options[@]}")) && [[ $trace_scenario == all || $trace_scenario == "$scenario" ]]; then
        runner=("${trace_options[@]}" -o "socket-trace-$leg" sipp)
    fi
    # SIPp reserves two UDP ports per call. Leave room for bind retries.
    local max_port=$((port + 2499))
    shift 4
    (cd "$scenario"; exec "${runner[@]}" "$@" -sf "$leg.xml" -i "$address" -p 5060 -mi "$address" \
        -min_rtp_port "$port" -max_rtp_port "$max_port" "${options[@]}" -stf "$leg.csv") \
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
start_leg bridge uac 192.168.57.10 31000 192.168.57.20:5060 -r "$cps" -rp 1000
start_leg transcode uac 192.168.57.11 33000 192.168.57.20:5060 -r "$cps" -rp 1000
for index in "${!pids[@]}"; do
    status=0
    wait "${pids[index]}" || status=$?
    printf '%s\t%d\n' "${legs[index]}" "$status" | tee -a sipp-exits.tsv
done
pids=()
date -u +%FT%TZ > ended-utc.txt
sleep .4
if [[ $udp_sample ]]; then
    kill -TERM "$udp_sample"
    wait "$udp_sample" || [[ $? == 143 ]]
    udp_sample=
fi
kill -INT "$capture"
wait "$capture"
capture=
grep -Fxq '0 packets dropped by kernel' capture.log
python3 -B "$here/verify-mixed-cdr-rtp.py" "$calls"
