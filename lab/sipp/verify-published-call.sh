#!/usr/bin/env bash
# Run one PCMA call through an already-started isolated OpenSIPS.
set -euo pipefail
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
sbc=${2:-172.26.2.110}
number=${3:-7000}
uas=${4:-192.168.56.30}
transport=${LUMINOR_LAB_SIP_TRANSPORT:-udp}
sipp_transport=()
capture_filter=udp
sip_port=5060
callee_port=5060
if [[ $transport == tcp ]]; then
    sipp_transport=(-t t1)
    capture_filter='udp or tcp port 5060'
elif [[ $transport == tls ]]; then
    sipp_transport=(-t t1)
    sip_port=5070
    callee_port=5071
    capture_filter='udp or tcp port 5061'
else
    [[ $transport == udp ]]
fi
[[ $sbc == 172.26.2.110 || $sbc == 192.168.56.20 ]]
[[ $uas == 192.168.56.30 || $uas == 192.168.56.31 ]]
[[ $number =~ ^[0-9]{1,20}$ ]]
scenarios=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -- "${1:?use a new evidence directory}"
cd -- "$1"
capture= callee=
cleanup() {
    for pid in "$callee" "$capture"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
sed "s/7000/$number/g" "${5:-$scenarios/p0-uac.xml}" > uac.xml
cp "$scenarios/p0-uas.xml" uas.xml
if [[ $transport == tls ]]; then
    sed -i 's/\[transport\]/TLS/g; s/\[remote_ip\]:\[remote_port\]/192.168.56.20:5061/g; s/INVITE sip:/INVITE sips:/' uac.xml
    sed -i 's/\[transport\]/TLS/g; s/\[local_port\]/5061/g' uas.xml
fi
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
tcpdump --immediate-mode -ni lo -U -s0 -w call.pcap "$capture_filter" > tcpdump.log 2>&1 &
capture=$!
sdes=${LUMINOR_LAB_SDES_CALLEE:-0}
if [[ $sdes == 1 ]]; then
    [[ $transport == tls ]]
    python3 "$scenarios/sdes-uas.py" "$uas" "$callee_port" "$sbc" > uas.log 2>&1 &
else
    sipp -sf uas.xml -i "$uas" -p "$callee_port" -mi "$uas" "${sipp_transport[@]}" \
        -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -timeout 30s -timeout_error > uas.log 2>&1 &
fi
callee=$!
sleep .5
kill -0 "$capture" "$callee"
sipp "$sbc:$sip_port" -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 "${sipp_transport[@]}" \
    -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -timeout 30s -timeout_error > uac.log 2>&1
wait "$callee"
callee=
kill -TERM "$capture"
wait "$capture"
capture=
if [[ $transport == tls ]]; then
    incoming=$(awk '/^Call-ID:/ {print $2; exit}' uac_*_messages.log | tr -d '\r')
    logs=(uas_*_messages.log)
    if [[ $sdes == 1 ]]; then logs=(uas.log); fi
    outgoing=$(awk '/^Call-ID:/ {print $2; exit}' "${logs[@]}" | tr -d '\r')
    [[ -n $incoming && $outgoing == B2B.* && $incoming != "$outgoing" ]]
    printf 'PASS: distinct TLS dialogs %s and %s\n' "$incoming" "$outgoing" | tee dialogs.txt
else
    python3 "$scenarios/check-sip-dialogs.py" call.pcap --sbc "$sbc" --uas "$uas" | tee dialogs.txt
fi
python3 "$scenarios/extract-pcma.py" call.pcap received-uac.wav --sbc "$sbc" --endpoint 192.168.56.10 --port 21000
if [[ $sdes == 1 ]]; then
    ffmpeg -v error -f alaw -ar 8000 -ac 1 -i received-uas.alaw received-uas.wav
else
    python3 "$scenarios/extract-pcma.py" call.pcap received-uas.wav --sbc "$sbc" --endpoint "$uas" --port 22000
fi
python3 "$scenarios/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
sha256sum call.pcap > SHA256SUMS
