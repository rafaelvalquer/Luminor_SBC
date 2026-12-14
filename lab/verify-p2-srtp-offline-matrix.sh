#!/usr/bin/env bash
# Exercise SDES profiles in disposable namespaces, without a kernel module.
set -euo pipefail
umask 077
[[ $# == 2 ]]
out=$(realpath -m -- "$1")
mode=$2
case $mode in USERSPACE|AUTO|KERNEL) ;; *) exit 2 ;; esac
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
mkdir -m 0700 -- "$out"
export LUMINOR_MEDIA_MODE="$mode" LUMINOR_MEDIA_KERNEL_TABLE=42

run_case() {
    local profile=$1 scenario=$2 label="$1-$2"
    local verify_path=${3:-1}
    local -x LUMINOR_LAB_VERIFY_MEDIA_PATH=$verify_path
    LUMINOR_LAB_SDES_REINVITE="$scenario" bash "$repo/lab/run-p1-tls-isolated.sh" "$out/$label" "$profile" \
        >"$out/$label.log" 2>&1
}

if [[ $mode == KERNEL ]]; then
    if run_case sdes-both compatible-change; then
        echo 'FAIL: KERNEL started in the offline fallback matrix' >&2
        exit 1
    fi
    case_dir=$out/sdes-both-compatible-change
    grep -Fxq 'RTPengine KERNEL: kernel module is unavailable in this environment' "$case_dir/engines/rtpengine.log"
    if grep -Fq 'Listeners available' "$case_dir/launcher.log" || [[ -e $case_dir/call/call.pcap ]]; then
        echo 'FAIL: signaling or the call started after refusing KERNEL' >&2
        exit 1
    fi
    echo 'PASS: KERNEL refused startup before signaling'
    exit
fi

for profile in sdes-both sdes-ingress sdes-egress; do
    for scenario in compatible-change reverse-change; do
        run_case "$profile" "$scenario"
        python3 -B "$repo/lab/check-p2-srtp-media-path.py" "$out/$profile-$scenario" \
            "$profile" "$mode" USERSPACE changed >"$out/$profile-$scenario.json"
        echo "PASS: $mode $profile $scenario"
    done
done

run_case sdes-both peer-reject-change
python3 -B "$repo/lab/check-p2-srtp-media-path.py" "$out/sdes-both-peer-reject-change" \
    sdes-both "$mode" USERSPACE stable >"$out/sdes-both-peer-reject-change.json"
echo "PASS: $mode sdes-both peer-reject-change preserved the media path"

run_case sdes-both relay-timeout 0
echo "PASS: $mode sdes-both relay-timeout preserved authenticated audio"
run_case sdes-both answer-timeout 0
echo "PASS: $mode sdes-both answer-timeout ended both legs and cleared media"

cd -- "$out"
for trace in */call/call.pcap; do
    grep -Fxq '0 packets dropped by kernel' "${trace%/*}/tcpdump.log"
done
sha256sum */call/call.pcap > pcaps.sha256
