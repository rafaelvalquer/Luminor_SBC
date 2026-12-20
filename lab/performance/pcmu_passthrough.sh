#!/usr/bin/env bash
# Prova funcional PCMU, G.729, G.722 ou Opus no runtime candidato já preparado na Lightsail.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
self=$(realpath -e -- "$0")
repo=$(cd -- "$(dirname -- "$self")/../.." && pwd -P)

case "${1:-}" in
--worker|--namespace) ;;
*)
    fixtures=
    if [[ $# == 2 ]]; then
        codec=PCMU
    elif [[ $# == 3 && $3 == --g722 ]]; then
        codec=G722
    elif [[ $# == 3 && $3 == --opus ]]; then
        codec=OPUS
    elif [[ $# == 4 && $3 == --g729-fixtures ]]; then
        codec=G729
        fixtures=$(realpath -e -- "$4")
        [[ -d $fixtures ]]
    else
        echo "uso: bash pcmu_passthrough.sh <raiz privada> <índice runtime JSON> [--g722 | --opus | --g729-fixtures diretório]" >&2
        exit 2
    fi
    base=$(realpath -e -- "$1")
    index=$(realpath -e -- "$2")
    lock="$HOME/luminor-lab/aws-suite.lock"
    [[ -d $base && -O $base && $(stat -c %a "$base") == 700 && -f $lock ]]
    for tool in ffmpeg tshark tcpdump ip ss sipp systemd-run python3 unshare taskset; do
        command -v "$tool" >/dev/null
    done
    if [[ $codec == OPUS ]]; then
        command -v text2pcap >/dev/null
        version_status=0
        version=$(sipp -v 2>&1) || version_status=$?
        # SIPp 3.7.3 usa 99 para a saída de versão.
        [[ $version_status == 0 || $version_status == 99 ]]
        grep -Eq 'SIPp .*PCAP' <<< "$version"
        python3 -B -c 'from ctypes import CDLL; CDLL("libopus.so.0")'
    fi
    out=$(mktemp -d "$base/${codec,,}.XXXXXXXX")
    PYTHONPATH="$repo/lab/performance" python3 -B -c '
from pathlib import Path
import sys
from routed_calibration import runtime_index
sys.stdout.buffer.write(runtime_index(Path(sys.argv[1])))
' "$index" > "$out/runtime.index"
    unit="luminor-perf-${codec,,}-${out##*.}"
    printf "evidências=%s unidade=%s\n" "$out" "$unit"
    privilege=()
    if (( EUID != 0 )); then privilege=(sudo -n); fi
    exec "${privilege[@]}" systemd-run --unit="$unit" --wait --pipe --collect \
        -p RuntimeMaxSec=90s -p TimeoutStopSec=12s -p KillMode=control-group -p TasksMax=96 \
        -p MemoryMax=275M -p LimitFSIZE=32M -p UMask=0077 \
        /usr/bin/flock -n -E 75 "$lock" /bin/bash "$self" --worker "$out" "$codec" "$fixtures"
    ;;
esac

[[ $# == 4 && -n ${INVOCATION_ID:-} ]]
codec=$3
fixtures=$4
[[ ( ( $codec == PCMU || $codec == G722 || $codec == OPUS ) && -z $fixtures ) || ( $codec == G729 && -d $fixtures ) ]]
report="${codec,,}.json"
cd -- "$2"
if [[ $1 == --worker ]]; then
    [[ $(df --output=avail -k . | tail -1) -ge 1081344 ]]
    [[ $(awk '/^MemAvailable:/ {print $2}' /proc/meminfo) -ge 163840 ]]
    taskset -c 0 /bin/true
    taskset -c 1 /bin/true
    snapshot() {
        ip -br address | sort
        ip -4 route show default
        ip -6 route show default | sed -E 's/ expires [0-9]+sec//g'
        ss -H -lntu | awk '{print $1, $5}' | sort
    }
    finish() {
        local status=$?
        trap - EXIT
        snapshot > host.after || status=1
        cmp -s host.before host.after || status=1
        if (( status == 0 )); then mv -T -- "$report.tmp" "$report" || status=1; fi
        printf "%s\n" "$status" > exit-status
        exit "$status"
    }
    snapshot > host.before
    trap finish EXIT
    trap 'exit 124' TERM INT HUP
    ln -s -- "$repo/lab" lab
    unshare --net /bin/bash "$self" --namespace "$PWD" "$codec" "$fixtures"
    exit
fi

[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) -eq 1 && -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
[[ -f runtime.index && ! -e rc2 && ! -e pcma-shard ]]
ip link set lo up
for last in 10 20 30; do ip address add "192.168.56.$last/32" dev lo; done
printf "SBC=vCPU 0 (%s)\nSIPp e captura=vCPU 1 (%s)\n" \
    "$(cat /sys/devices/system/cpu/cpu0/topology/thread_siblings_list)" \
    "$(cat /sys/devices/system/cpu/cpu1/topology/thread_siblings_list)" > afinidade.txt
prepare_args=(prepare . --codec "$codec")
if [[ $fixtures ]]; then prepare_args+=(--g729-fixtures "$fixtures"); fi
taskset -c 1 python3 -B "$repo/lab/performance/pcmu_passthrough.py" "${prepare_args[@]}"

engine= capture= uas= uac=
cleanup() {
    for pid in "$uac" "$uas" "$capture" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' TERM INT HUP

snapshot_ng() {
    PYTHONPATH="$repo/lab" taskset -c 1 python3 -B -c '
import json
import sys
import time
from rtpengine_ng import exchange, request
reply = exchange({"command": "statistics"})
if reply.get("result") != "ok":
    raise ValueError("RTPengine não confirmou as estatísticas")
sample = {"sessoes": request("list"), "transcoders": reply["statistics"]["transcoders"]}
if sys.argv[1] == "active":
    sample["captured_ns"] = time.time_ns()
print(json.dumps(sample))
' "${1:-}"
}

taskset -c 0 /bin/bash "$repo/lab/performance/routed_sbc.sh" routed hold userspace lightsail 50 20199 \
    > sbc.log 2>&1 &
engine=$!
for ((n=0; n<60; n++)); do
    kill -0 "$engine"
    if grep -Fxq "READY SBC" sbc.log; then break; fi
    sleep .1
done
grep -Fxq "READY SBC" sbc.log
snapshot_ng > ng-before.json
taskset -c 1 tcpdump -ni lo -B 2048 -Z root -w call.pcap udp > capture.log 2>&1 &
capture=$!
for ((n=0; n<40; n++)); do
    kill -0 "$capture"
    if grep -q "listening on" capture.log; then break; fi
    sleep .1
done
grep -q "listening on" capture.log

sipp_common=(-m 1 -l 1 -timeout 18s -timeout_error)
uas_playback=()
uac_playback=()
if [[ $codec == OPUS ]]; then
    uas_playback=(-mp 22000)
    uac_playback=(-mp 21000)
fi
taskset -c 1 sipp -sf uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 \
    -min_rtp_port 22000 -max_rtp_port 22019 "${uas_playback[@]}" "${sipp_common[@]}" > uas.log 2>&1 &
uas=$!
for ((n=0; n<40; n++)); do
    kill -0 "$uas"
    if ss -H -lun "sport = :5060" | grep -Fq "192.168.56.30:5060"; then break; fi
    sleep .1
done
ss -H -lun "sport = :5060" | grep -Fq "192.168.56.30:5060"
taskset -c 1 sipp 192.168.56.20:5060 -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 \
    -min_rtp_port 21000 -max_rtp_port 21019 -r 1 "${uac_playback[@]}" "${sipp_common[@]}" > uac.log 2>&1 &
uac=$!
if [[ $codec == OPUS ]]; then
    sleep 1.5
    kill -0 "$uac" "$uas"
    snapshot_ng active > ng-active.json
fi
wait "$uac"
uac=
wait "$uas"
uas=
sleep .5
kill -TERM "$capture"
wait "$capture"
capture=
snapshot_ng > ng-after.json
kill -TERM "$engine"
wait "$engine"
engine=
taskset -c 1 python3 -B "$repo/lab/performance/pcmu_passthrough.py" verify . --codec "$codec" > "$report.tmp"
