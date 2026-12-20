#!/usr/bin/env bash
# Sondas SIP Only no UDP IPv4 do runtime pareado, sem alterar a configuração.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
self=$(realpath -e -- "$0")
repo=$(cd -- "$(dirname -- "$self")/../.." && pwd -P)

if [[ ${1:-} != --worker && ${1:-} != --namespace ]]; then
    [[ $# == 2 ]] || { echo "uso: bash sip_only_probe.sh <raiz privada> <índice runtime JSON>" >&2; exit 2; }
    base=$(realpath -e -- "$1")
    index=$(realpath -e -- "$2")
    lock="$HOME/luminor-lab/aws-suite.lock"
    [[ -d $base && -O $base && $(stat -c %a "$base") == 700 && -f $lock ]]
    for tool in ip ss tcpdump tshark systemd-run unshare python3 taskset; do command -v "$tool" >/dev/null; done
    out=$(mktemp -d "$base/sip-only.XXXXXXXX")
    PYTHONPATH="$repo/lab/performance" python3 -B -c '
from pathlib import Path
import sys
from routed_calibration import runtime_index
sys.stdout.buffer.write(runtime_index(Path(sys.argv[1])))
' "$index" > "$out/runtime.index"
    unit="luminor-perf-sip-only-${out##*.}"
    printf "evidências=%s unidade=%s\n" "$out" "$unit"
    privilege=()
    if (( EUID != 0 )); then privilege=(sudo -n); fi
    exec "${privilege[@]}" systemd-run --unit="$unit" --wait --pipe --collect \
        -p RuntimeMaxSec=120s -p TimeoutStopSec=12s -p KillMode=control-group -p TasksMax=96 \
        -p MemoryMax=275M -p LimitFSIZE=16M -p UMask=0077 \
        /usr/bin/flock -n -E 75 "$lock" /bin/bash "$self" --worker "$out"
fi

[[ $# == 2 && -n ${INVOCATION_ID:-} ]]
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
        if (( status == 0 )); then mv -T -- sip-only.json.tmp sip-only.json || status=1; fi
        printf "%s\n" "$status" > exit-status
        exit "$status"
    }
    snapshot > host.before
    trap finish EXIT
    trap 'exit 124' TERM INT HUP
    unshare --net /bin/bash "$self" --namespace "$PWD"
    exit
fi

[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) -eq 1 && -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
ip link set lo up
for last in 10 20 30; do ip address add "192.168.56.$last/32" dev lo; done
ip -j addr > namespace.json
readlink /proc/self/ns/net > namespace-id.txt

for probe in sem-m porta-zero; do
    mkdir -m 700 "$probe"
    (
        cp -- runtime.index "$probe/runtime.index"
        cd -- "$probe"
        ln -s -- "$repo/lab" lab
        engine= capture=
        cleanup() {
            for pid in "$capture" "$engine"; do
                if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
            done
        }
        trap cleanup EXIT
        taskset -c 0 /bin/bash "$repo/lab/performance/routed_sbc.sh" routed hold userspace lightsail 45 20199 > sbc.log 2>&1 &
        engine=$!
        for ((n=0;n<60;n++)); do
            kill -0 "$engine"
            if grep -Fxq "READY SBC" sbc.log; then break; fi
            sleep .1
        done
        grep -Fxq "READY SBC" sbc.log
        python3 -B "$repo/lab/rtpengine_ng.py" list > ng-before.json
        taskset -c 1 tcpdump --immediate-mode -ni lo -U -B 2048 -Z root -w call.pcap udp > capture.log 2>&1 &
        capture=$!
        for ((n=0;n<40;n++)); do
            kill -0 "$capture"
            if grep -q "listening on" capture.log; then break; fi
            sleep .1
        done
        grep -q "listening on" capture.log
        probe_cmd=(taskset -c 1 python3 -B "$repo/lab/performance/sip_only_probe.py")
        "${probe_cmd[@]}" dial "$probe" > dial.log 2>&1
        python3 -B "$repo/lab/rtpengine_ng.py" list > ng-after.json
        sleep .3
        kill -TERM "$capture"
        wait "$capture"
        capture=
        "${probe_cmd[@]}" wait-drain > ng-drain.json
        kill -TERM "$engine"
        wait "$engine"
        engine=
        ss -H -lun > sockets.after
        if grep -Eq "192\\.168\\.56\\.(10|20|30):|127\\.0\\.0\\.1:2223" sockets.after; then
            echo "Socket SIP ou NG residual no namespace da sonda" >&2
            exit 1
        fi
        "${probe_cmd[@]}" report "$probe" > probe.json
    )
done
python3 -B -c '
import json
from pathlib import Path
sondas = [json.loads(Path(mode, "probe.json").read_bytes()) for mode in ("sem-m", "porta-zero")]
print(json.dumps({"schema": 1, "escopo": "sondas SIP Only no runtime pareado Lightsail",
                  "transporte": "UDP IPv4", "sondas": sondas}, ensure_ascii=False, indent=2))
' > sip-only.json.tmp
