#!/bin/bash
# Run inside the disposable Debian image with /src and /package read-only and /proof writable.
set -Eeuo pipefail
umask 077
capture_packets=256
scenario=()
if (( $# )); then
    [[ $# == 1 && $1 == --source-switch ]]
    capture_packets=92
    scenario=("$1")
fi
[[ -e /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
dpkg-deb -x /package/rtpengine.deb /tmp/rtp
rtp=/tmp/rtp/usr/lib/luminor/sbc/rtpengine/rtpengine
"$rtp" --version 2>&1 | tee /proof/version.txt
sha256sum /package/rtpengine.deb "$rtp" > /proof/binaries.sha256
pids=()
cleanup() {
    if (( ${#pids[@]} )); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
for mos in cq lq; do
    "$rtp" --config-file=none --foreground --log-stderr --table=-1 --interface=127.0.0.1 \
        --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20099 --delete-delay=0 --mos="$mos" --log-level=7 \
        >"/proof/$mos-rtpengine.log" 2>&1 &
    daemon=$!
    pids=("$daemon")
    python3 -B /src/lab/rtpengine_ng.py --wait 5 ping
    # Capture the known NG, RTP and RTCP datagram count for this scenario.
    timeout 20s tcpdump -i lo -n -U -s 0 -c "$capture_packets" -w "/proof/$mos.pcap" \
        'udp and (port 2223 or portrange 20000-20099)' >"/proof/$mos-capture.log" 2>&1 &
    capture=$!
    pids+=("$capture")
    for _ in {1..40}; do
        grep -qs 'listening on' "/proof/$mos-capture.log" && break
        kill -0 "$capture"
        sleep .05
    done
    grep -qs 'listening on' "/proof/$mos-capture.log"
    python3 -B /src/lab/check-p7-rtcp-quality.py --output "/proof/$mos.json" --mos "$mos" "${scenario[@]}" | tee "/proof/$mos-replies.log"
    # Drain the final packets from the capture ring before stopping the daemon.
    wait "$capture"
    pids=("$daemon")
    cleanup
    pids=()
    grep -Fxq "$capture_packets packets captured" "/proof/$mos-capture.log"
    grep -Fxq '0 packets dropped by kernel' "/proof/$mos-capture.log"
    python3 -B /src/lab/check-p7-rtcp-quality.py --output "/proof/$mos.json" --mos "$mos" "${scenario[@]}" \
        --capture "/proof/$mos.pcap" | tee "/proof/$mos-wire.log"
done
