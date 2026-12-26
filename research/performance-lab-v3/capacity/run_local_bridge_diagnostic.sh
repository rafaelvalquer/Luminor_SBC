#!/usr/bin/env bash
# Diagnóstico de captura simultânea em namespaces Linux descartáveis.
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(realpath "$here/../../..")
runtime=$(realpath "${1:?informe o bundle Linux}")
out=${2:?informe o diretório de saída novo}
layout=${3:-shared}
profile=${4:-c16}
case $layout in
    shared|split|split-no-stdin|direct|direct-no-stdin|direct-syscalls|direct-syscalls-no-stdin|bridge-no-stdin|f-no-stdin|observed-no-stdin|p4-1x4|p4-2x2|p4-4x1|p4-native-2x2|p4-1x8|p4-2x4|p4-4x2|p4-8x1) ;;
    *) exit 2 ;;
esac
[[ $layout != observed-no-stdin || $profile == c128-epoll || $profile == c1000-epoll ]]
shards=1
pollers=4
rtp_samples=1
deadline=130
strict=()
poller_args=()
observer_args=()
resource_args=()
user_namespace=(--user --map-root-user)
if [[ ${LUMINOR_BRIDGE_TRACEFS:-} || ${LUMINOR_BRIDGE_TID_HELPER:-} || ${LUMINOR_BRIDGE_TRACE_INSTANCE:-} ]]; then
    [[ $EUID == 0 && $layout == bridge-no-stdin && $profile =~ ^(c16|c1000|c1125)$ ]]
    observer_args=(--bridge-engine-sched "${LUMINOR_BRIDGE_TRACEFS:?}" "${LUMINOR_BRIDGE_TID_HELPER:?}" "${LUMINOR_BRIDGE_TRACE_INSTANCE:?}")
    if [[ ${LUMINOR_BRIDGE_TRACE_OFFSET:-} || ${LUMINOR_BRIDGE_TRACE_DURATION:-} ]]; then
        observer_args+=(--bridge-sched-slice "${LUMINOR_BRIDGE_TRACE_OFFSET:?}" "${LUMINOR_BRIDGE_TRACE_DURATION:?}")
    fi
    if [[ ${LUMINOR_BRIDGE_TRACE_BUFFER_KIB:-} ]]; then
        observer_args+=(--bridge-sched-buffer-kib "$LUMINOR_BRIDGE_TRACE_BUFFER_KIB")
    fi
    user_namespace=()
fi
case $profile in
    p4-c128)
        [[ $layout == p4-* ]]
        arm=${layout##*-}
        instances=${arm%x*}
        workers=${arm#*x}
        unset LD_PRELOAD LUMINOR_RTPENGINE_EXTRA_ARGS LUMINOR_RTPENGINE_IO_URING_BUFFERS
        calls=128; caps=10; window=30; settle=5
        shards=$((instances * workers)); rtp_samples=3; deadline=160
        strict=(--strict-measurement --opensips-startup-timeout 45)
        ;;
    c16) calls=16; caps=4; window=5; settle=2 ;;
    c16-host-cpu)
        [[ $layout == bridge-no-stdin ]]
        unset LD_PRELOAD LUMINOR_RTPENGINE_EXTRA_ARGS LUMINOR_RTPENGINE_IO_URING_BUFFERS
        calls=16; caps=4; window=30; settle=2
        rtp_samples=3
        ;;
    c128)
        [[ $layout == direct-no-stdin || $layout == split-no-stdin ]]
        calls=128; caps=10; window=20; settle=5
        ;;
    c128-epoll|c1000-epoll)
        [[ $layout == bridge-no-stdin || $layout == observed-no-stdin ]]
        unset LD_PRELOAD LUMINOR_EPOLL_OBSERVER_EXE LUMINOR_EPOLL_OBSERVER_OUTPUT
        unset LUMINOR_RTPENGINE_EXTRA_ARGS LUMINOR_RTPENGINE_IO_URING_BUFFERS
        calls=128; caps=10; window=30; settle=5
        pollers=32; rtp_samples=3; deadline=160
        if [[ $profile == c1000-epoll ]]; then
            calls=1000; window=60; shards=2; deadline=600
        fi
        strict=(--strict-measurement --opensips-startup-timeout 45)
        poller_size=${LUMINOR_P1_POLLER_SIZE:-128}
        case $poller_size in
            16|32|64|128|256) ;;
            *) exit 2 ;;
        esac
        poller_args=(--rtpengine-poller-size "$poller_size")
        if [[ $layout == observed-no-stdin ]]; then
            observer_args=(--rtpengine-epoll-observer "${LUMINOR_P1_EPOLL_OBSERVER:?informe o interpositor do laboratório}")
        fi
        ;;
    c1000|c1125)
        [[ $layout == bridge-no-stdin || $layout == f-no-stdin ]]
        [[ $profile != c1125 || $layout == bridge-no-stdin ]]
        calls=1000; caps=10; window=60; settle=5
        if [[ $profile == c1125 ]]; then calls=1125; fi
        shards=2; pollers=32; rtp_samples=3; deadline=600
        strict=(--strict-measurement --opensips-startup-timeout 45)
        if [[ $layout == f-no-stdin ]]; then
            pollers=16
            poller_args=(--rtpengine-poller-per-thread)
        fi
        ;;
    c1250)
        [[ $layout == direct-no-stdin || $layout == bridge-no-stdin ]]
        calls=1250; caps=10; window=60; settle=5
        shards=2; pollers=32; rtp_samples=3; deadline=660
        strict=(--strict-measurement)
        ;;
    *) exit 2 ;;
esac
[[ $layout != p4-* || $profile == p4-c128 ]]

if [[ $# -le 4 ]]; then
    mkdir -- "$out"
    if [[ $profile == p4-c128 ]]; then
        for location in /dev/shm "$out" "$runtime"; do
            space=$(df -PB1 -- "$location" | awk 'NR==2 {print $4}')
            if [[ ! $space =~ ^[0-9]+$ || $space -lt 104857600 ]]; then
                printf 'Espaço insuficiente para %s em %s: %s bytes\n' "$profile" "$location" "$space" >&2
                exit 2
            fi
        done
    fi
    if [[ $profile == c1000 || $profile == c1125 || $profile == c1250 || $profile == c1000-epoll ]]; then
        for location in /dev/shm "$out"; do
            space=$(df -PB1 -- "$location" | awk 'NR==2 {print $4}')
            if [[ $space -lt 419430400 ]]; then
                printf 'Espaço insuficiente para %s em %s: %s bytes\n' "$profile" "$location" "$space" >&2
                exit 2
            fi
        done
    fi
    scratch=$(mktemp -d /dev/shm/luminor-bridge.XXXXXXXX)
    status=0
    timeout --kill-after=15 "$deadline" unshare "${user_namespace[@]}" --net --pid --fork \
        --kill-child --mount-proc bash "$0" "$runtime" "$out" "$layout" "$profile" \
        "$(readlink /proc/self/ns/net)" "$(readlink /proc/self/ns/user)" "$scratch" || status=$?
    if ! cp -a -- "$scratch/." "$out/"; then
        printf 'Falha ao copiar evidências. Origem temporária: %s\n' "$scratch" >&2
        exit 1
    fi
    if [[ $scratch == /dev/shm/luminor-bridge.* && -d $scratch ]]; then
        rm -rf -- "$scratch"
    fi
    exit "$status"
fi

[[ $# == 7 && $$ == 1 && $5 != "$(readlink /proc/self/ns/net)" ]]
[[ ${#observer_args[@]} != 0 && ${#user_namespace[@]} == 0 || $6 != "$(readlink /proc/self/ns/user)" ]]
scratch=$7
[[ $scratch == /dev/shm/luminor-bridge.* && -d $scratch ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
[[ -x $runtime/bin/opensips && -x $runtime/bin/rtpengine && -d $runtime/modules && -d $runtime/lib ]]
sipp=$(command -v sipp)
cpus=$(python3 -B -c 'import os; print(*sorted(os.sched_getaffinity(0)))')
read -r -a allowed <<< "$cpus"
if [[ $profile == c1000 || $profile == c1125 || $profile == c1250 || $profile == c128-epoll || $profile == c1000-epoll || $profile == p4-c128 ]]; then
    sbc_cpu=16,18,20,22
    if [[ $profile == p4-c128 && $shards == 8 ]]; then
        sbc_cpu=4,6,8,10,$sbc_cpu
    fi
    support_cpu=14
    uac_cpus=24,26,28,30
    uas_cpus=$uac_cpus
    python3 -B - "$scratch/affinity.json" "$sbc_cpu" <<'PY'
import json
import os
from pathlib import Path
import sys

required = {14, 24, 26, 28, 30} | {int(cpu) for cpu in sys.argv[2].split(",")}
available = os.sched_getaffinity(0)
if not required <= available:
    sys.exit(f"CPUs reservadas ausentes do cpuset efetivo: {sorted(required - available)}")
siblings = {
    cpu: Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text().strip()
    for cpu in sorted(required)
}
if len(set(siblings.values())) != len(required):
    sys.exit("A reserva do ensaio compartilha irmãos SMT entre CPUs lógicas selecionadas.")
Path(sys.argv[1]).write_text(json.dumps({"allowed": sorted(available), "siblings": siblings}, indent=2) + "\n")
PY
elif [[ $layout != shared ]]; then
    [[ ${#allowed[@]} -ge 6 ]]
    sbc_cpu=${allowed[0]}
    support_cpu=${allowed[5]}
    uac_cpus=${allowed[1]},${allowed[2]}
    uas_cpus=${allowed[3]},${allowed[4]}
else
    [[ ${#allowed[@]} -ge 3 ]]
    sbc_cpu=${allowed[0]}
    support_cpu=${allowed[2]}
    uac_cpus=${allowed[1]}
    uas_cpus=$uac_cpus
fi
gen_cpus=$uac_cpus
if [[ $uas_cpus != "$uac_cpus" ]]; then
    gen_cpus+=,$uas_cpus
fi
ip link set lo up
capture_user=$(id -un)
stdin_args=()
if [[ $layout == *-no-stdin ]]; then
    stdin_args=(--sipp-no-stdin)
fi
if [[ $profile == p4-c128 ]]; then
    selection=()
    if [[ $layout == p4-native-* ]]; then
        selection=(--p4-native-selection)
    fi
    exec taskset -c "$support_cpu" python3 -B "$repo/benchmarks/capacity-cps10/generator/experiment.py" \
        --runtime "$runtime" --compile-trunks "$repo/engines/opensips/compile-trunks.py" \
        --sipp "$sipp" --machine ryzen-local-diagnostic --mode bridge --run-id "wsl-$layout-c128" \
        --calls "$calls" --caps "$caps" --window "$window" --settle "$settle" --shards "$shards" \
        --sbc-cpus "$sbc_cpu" --gen-cpus "$gen_cpus" --uac-cpus "$uac_cpus" --uas-cpus "$uas_cpus" \
        --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" --p4-instances "$instances" \
        "${selection[@]}" \
        --capture sip --rtp-capture sample --rtp-sample-seconds 1.2 --rtp-sample-count "$rtp_samples" \
        --keep-full-pcap --exploration --sipp-no-stdin "${strict[@]}" --out "$scratch/bridge"
fi
if [[ $layout == direct* ]]; then
    trace=()
    if [[ $layout == direct-syscalls* ]]; then
        trace=(--sipp-syscall-summary)
    fi
    taskset -c "$support_cpu" python3 -B "$repo/benchmarks/capacity-cps10/generator/generator_direct.py" \
        --sipp "$sipp" --mode bridge --run-id "wsl-$layout-$profile" \
        --calls "$calls" --caps "$caps" --window "$window" --settle "$settle" \
        --shards "$shards" --sample-sipp-tasks --gen-cpus "$gen_cpus" --uac-cpus "$uac_cpus" --uas-cpus "$uas_cpus" \
        --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" --capture sip --rtp-sample-seconds 1.2 \
        --keep-full-pcap "${trace[@]}" "${stdin_args[@]}" --out "$scratch/direct"
    exit
fi
export LUMINOR_NG_TCPDUMP_USER=$capture_user
run_id=wsl-bridge-diagnostic-$profile-$layout
if [[ $profile == c1000 || $profile == c1125 || $profile == c128-epoll || $profile == c1000-epoll || $profile == c16-host-cpu ]]; then
    run_id=$(basename -- "$out")
fi
if [[ ${LUMINOR_BRIDGE_PAIR_RESOURCES:-} ]]; then
    [[ $layout == bridge-no-stdin && ${#observer_args[@]} == 0 ]]
    case $LUMINOR_BRIDGE_PAIR_RESOURCES/$profile in
        1125/c1000|1125/c1125|1250/c1125|1250/c1250) ;;
        *) exit 2 ;;
    esac
    run_id=$(basename -- "$out")
    strict=(--strict-measurement --opensips-startup-timeout 45)
    resource_args=(--opensips-shm-mib 2048 --rtpengine-sizing-calls "$LUMINOR_BRIDGE_PAIR_RESOURCES")
fi
taskset -c "$support_cpu" bash "$here/../network/observe_ng.sh" "$scratch/ng" \
    python3 -B "$repo/benchmarks/capacity-cps10/generator/experiment.py" \
    --runtime "$runtime" --compile-trunks "$repo/engines/opensips/compile-trunks.py" \
    --sipp "$sipp" --machine ryzen-local-diagnostic --mode bridge --run-id "$run_id" \
    --calls "$calls" --caps "$caps" --window "$window" --settle "$settle" --shards "$shards" --sample-sipp-tasks \
    --sbc-cpus "$sbc_cpu" --gen-cpus "$gen_cpus" --uac-cpus "$uac_cpus" --uas-cpus "$uas_cpus" \
    --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" \
    --rtpengine-threads "$pollers" --capture sip --rtp-capture sample \
    --rtp-sample-seconds 1.2 --rtp-sample-count "$rtp_samples" --keep-full-pcap --exploration \
    "${poller_args[@]}" "${observer_args[@]}" "${resource_args[@]}" "${strict[@]}" "${stdin_args[@]}" --out "$scratch/bridge"
