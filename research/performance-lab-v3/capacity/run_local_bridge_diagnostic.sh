#!/usr/bin/env bash
# Canário funcional da captura simultânea, em namespaces Linux descartáveis.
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
    shared|split|split-no-stdin|direct|direct-no-stdin|direct-syscalls|direct-syscalls-no-stdin) ;;
    *) exit 2 ;;
esac
case $profile in
    c16) calls=16; caps=4; window=5; settle=2 ;;
    c128)
        [[ $layout == direct-no-stdin || $layout == split-no-stdin ]]
        calls=128; caps=10; window=20; settle=5
        ;;
    *) exit 2 ;;
esac

if [[ $# -le 4 ]]; then
    exec timeout 100 unshare --user --map-root-user --net --pid --fork --kill-child --mount-proc \
        bash "$0" "$runtime" "$out" "$layout" "$profile" \
        "$(readlink /proc/self/ns/net)" "$(readlink /proc/self/ns/user)"
fi

[[ $# == 6 && $$ == 1 && $5 != "$(readlink /proc/self/ns/net)" && $6 != "$(readlink /proc/self/ns/user)" ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
[[ -x $runtime/bin/opensips && -x $runtime/bin/rtpengine && -d $runtime/modules && -d $runtime/lib ]]
sipp=$(command -v sipp)
cpus=$(python3 -B -c 'import os; print(*sorted(os.sched_getaffinity(0)))')
read -r -a allowed <<< "$cpus"
if [[ $layout != shared ]]; then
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
if [[ $layout != shared ]]; then
    gen_cpus+=,$uas_cpus
fi
mkdir -- "$out"
ip link set lo up
scratch=$(mktemp -d /dev/shm/luminor-bridge.XXXXXXXX)
finish() {
    if ! cp -a -- "$scratch/." "$out/"; then
        printf 'Falha ao copiar evidências. Origem temporária: %s\n' "$scratch" >&2
        return 1
    fi
    if [[ $scratch == /dev/shm/luminor-bridge.* && -d $scratch ]]; then
        rm -rf -- "$scratch"
    fi
}
trap finish EXIT
capture_user=$(id -un)
stdin_args=()
if [[ $layout == *-no-stdin ]]; then
    stdin_args=(--sipp-no-stdin)
fi
if [[ $layout == direct* ]]; then
    trace=()
    if [[ $layout == direct-syscalls* ]]; then
        trace=(--sipp-syscall-summary)
    fi
    taskset -c "$support_cpu" python3 -B "$repo/benchmarks/capacity-cps10/generator/generator_direct.py" \
        --sipp "$sipp" --mode bridge --run-id "wsl-$layout-$profile" \
        --calls "$calls" --caps "$caps" --window "$window" --settle "$settle" \
        --shards 1 --sample-sipp-tasks --gen-cpus "$gen_cpus" --uac-cpus "$uac_cpus" --uas-cpus "$uas_cpus" \
        --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" --capture sip --rtp-sample-seconds 1.2 \
        --keep-full-pcap "${trace[@]}" "${stdin_args[@]}" --out "$scratch/direct"
    exit
fi
export LUMINOR_NG_TCPDUMP_USER=$capture_user
taskset -c "$support_cpu" bash "$here/../network/observe_ng.sh" "$scratch/ng" \
    python3 -B "$repo/benchmarks/capacity-cps10/generator/experiment.py" \
    --runtime "$runtime" --compile-trunks "$repo/engines/opensips/compile-trunks.py" \
    --sipp "$sipp" --machine ryzen-local-diagnostic --mode bridge --run-id "wsl-bridge-diagnostic-$profile-$layout" \
    --calls "$calls" --caps "$caps" --window "$window" --settle "$settle" --shards 1 --sample-sipp-tasks \
    --sbc-cpus "$sbc_cpu" --gen-cpus "$gen_cpus" --uac-cpus "$uac_cpus" --uas-cpus "$uas_cpus" \
    --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" \
    --rtpengine-threads 4 --capture sip --rtp-capture sample --rtp-sample-seconds 1.2 \
    --keep-full-pcap --exploration "${stdin_args[@]}" --out "$scratch/bridge"
