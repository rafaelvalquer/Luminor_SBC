#!/bin/bash
# Run in a disposable Debian container or private network namespace.
set -Eeuo pipefail
umask 077
export LC_ALL=C
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
proof=$(realpath -e -- "${LUMINOR_RTCP_PROOF_DIR:-/proof}")
monologues=0
capture_packets=256
scenario=()
homer=()
capture_filter='udp and (port 2223 or portrange 20000-20099)'
if (( $# )); then
    [[ $# == 1 ]]
    case $1 in
        --source-switch)
            capture_packets=92
            scenario=(--source-switch)
            ;;
        --source-switch-hep)
            capture_packets=103
            scenario=(--source-switch --synthetic-sdes)
            homer=(--homer=127.0.0.1:19063 --homer-id=271)
            capture_filter='udp and (port 2223 or portrange 20000-20099 or port 19063)'
            ;;
        --epoch-hep)
            capture_packets=0
            monologues=1
            scenario=(--epochs)
            homer=(--homer=127.0.0.1:19063 --homer-id=271 --homer-enable-rtcp-monologues)
            capture_filter='udp and (port 2223 or portrange 20000-20099 or port 19063)'
            ;;
        --fanout-hep|--fanout-hep-monologues)
            capture_packets=0
            scenario=(--fanout)
            homer=(--homer=127.0.0.1:19063 --homer-id=271)
            if [[ $1 == --fanout-hep-monologues ]]; then
                monologues=1
                scenario+=(--monologues)
                homer+=(--homer-enable-rtcp-monologues)
            fi
            capture_filter='udp and (port 2223 or portrange 20000-20099 or port 19063)'
            ;;
        *) exit 2 ;;
    esac
fi
[[ -e /.dockerenv || $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
work=$(mktemp -d)
pids=()
cleanup() {
    if (( ${#pids[@]} )); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
if [[ -n ${LUMINOR_RTCP_PROOF_BINARY:-} ]]; then
    rtp=$(realpath -e -- "$LUMINOR_RTCP_PROOF_BINARY")
    sha256sum "$rtp" > "$proof/binaries.sha256"
else
    [[ $monologues == 0 ]]
    package=$(realpath -e -- "${LUMINOR_RTCP_PROOF_PACKAGE:-/package/rtpengine.deb}")
    dpkg-deb -x "$package" "$work"
    rtp=$work/usr/lib/luminor/sbc/rtpengine/rtpengine
    sha256sum "$package" "$rtp" > "$proof/binaries.sha256"
fi
"$rtp" --version 2>&1 | tee "$proof/version.txt"
collector=
if (( ${#homer[@]} )); then
    for artifact in hep-listener.log cq-hep.json lq-hep.json; do
        [[ ! -e "$proof/$artifact" && ! -L "$proof/$artifact" ]]
    done
    python3 -B "$repo/lab/check-p7-rtcp-hep.py" --discard >"$proof/hep-listener.log" 2>&1 &
    collector=$!
    pids=("$collector")
    for _ in {1..40}; do
        if grep -sFxq ready "$proof/hep-listener.log"; then break; fi
        kill -0 "$collector"
        sleep .05
    done
    grep -Fxq ready "$proof/hep-listener.log"
fi
for mos in cq lq; do
    "$rtp" --config-file=none --foreground --log-stderr --table=-1 --interface=127.0.0.1 \
        --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20099 --delete-delay=0 --mos="$mos" --log-level=7 "${homer[@]}" \
        >"$proof/$mos-rtpengine.log" 2>&1 &
    daemon=$!
    pids=("$daemon")
    if [[ -n $collector ]]; then pids+=("$collector"); fi
    python3 -B "$repo/lab/rtpengine_ng.py" --wait 5 ping
    capture_options=(-c "$capture_packets")
    if (( ! capture_packets )); then capture_options=(--immediate-mode); fi
    timeout 20s tcpdump -i lo -n -U -s 0 "${capture_options[@]}" -w "$proof/$mos.pcap" \
        "$capture_filter" >"$proof/$mos-capture.log" 2>&1 &
    capture=$!
    pids+=("$capture")
    for _ in {1..40}; do
        grep -qs 'listening on' "$proof/$mos-capture.log" && break
        kill -0 "$capture"
        sleep .05
    done
    grep -qs 'listening on' "$proof/$mos-capture.log"
    python3 -B "$repo/lab/check-p7-rtcp-quality.py" --output "$proof/$mos.json" --mos "$mos" "${scenario[@]}" | tee "$proof/$mos-replies.log"
    if (( ! capture_packets )); then
        # Stop the live capture after the fixture received the final report and deleted the call.
        kill -INT "$capture"
    fi
    wait "$capture"
    kill -TERM "$daemon"
    wait "$daemon" || true
    pids=()
    if [[ -n $collector ]]; then pids+=("$collector"); fi
    if (( capture_packets )); then grep -Fxq "$capture_packets packets captured" "$proof/$mos-capture.log"; fi
    grep -Fxq '0 packets dropped by kernel' "$proof/$mos-capture.log"
    if (( ! capture_packets )); then
        audit_mode=--fanout
        if [[ ${1:-} == --epoch-hep ]]; then audit_mode=--epochs; fi
        python3 -B "$repo/lab/check-p7-rtcp-hep.py" "$proof/$mos.pcap" "$audit_mode" "$proof/$mos.json" |
            tee "$proof/$mos-hep.json"
        continue
    fi
    python3 -B "$repo/lab/check-p7-rtcp-quality.py" --output "$proof/$mos.json" --mos "$mos" "${scenario[@]}" \
        --capture "$proof/$mos.pcap" | tee "$proof/$mos-wire.log"
    if [[ -n $collector ]]; then
        python3 -B "$repo/lab/check-p7-rtcp-hep.py" "$proof/$mos.pcap" | tee "$proof/$mos-hep.json"
    fi
done
