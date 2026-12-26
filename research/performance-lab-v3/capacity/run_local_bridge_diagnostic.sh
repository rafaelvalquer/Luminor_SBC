#!/usr/bin/env bash
# Canário funcional da captura simultânea, em namespaces Linux descartáveis.
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
repo=$(realpath "$here/../../..")
runtime=$(realpath "${1:?informe o bundle Linux}")
out=${2:?informe o diretório de saída novo}

if [[ $# == 2 ]]; then
    exec timeout 100 unshare --user --map-root-user --net --pid --fork --kill-child --mount-proc \
        bash "$0" "$runtime" "$out" "$(readlink /proc/self/ns/net)" "$(readlink /proc/self/ns/user)"
fi

[[ $# == 4 && $$ == 1 && $3 != "$(readlink /proc/self/ns/net)" && $4 != "$(readlink /proc/self/ns/user)" ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
[[ -x $runtime/bin/opensips && -x $runtime/bin/rtpengine && -d $runtime/modules && -d $runtime/lib ]]
sipp=$(command -v sipp)
cpus=$(python3 -B -c 'import os; print(*sorted(os.sched_getaffinity(0))[:3])')
read -r sbc_cpu gen_cpu support_cpu <<< "$cpus"
[[ -n $support_cpu ]]
mkdir -- "$out"
ip link set lo up
scratch=$(mktemp -d /dev/shm/luminor-bridge.XXXXXXXX)
finish() {
    cp -a -- "$scratch/." "$out/"
    if [[ $scratch == /dev/shm/luminor-bridge.* && -d $scratch ]]; then
        rm -rf -- "$scratch"
    fi
}
trap finish EXIT
capture_user=$(id -un)
export LUMINOR_NG_TCPDUMP_USER=$capture_user
taskset -c "$support_cpu" bash "$here/../network/observe_ng.sh" "$scratch/ng" \
    python3 -B "$repo/benchmarks/capacity-cps10/generator/experiment.py" \
    --runtime "$runtime" --compile-trunks "$repo/engines/opensips/compile-trunks.py" \
    --sipp "$sipp" --machine ryzen-local-diagnostic --mode bridge --run-id wsl-bridge-diagnostic-c16 \
    --calls 16 --caps 4 --window 5 --settle 2 --shards 1 \
    --sbc-cpus "$sbc_cpu" --gen-cpus "$gen_cpu" --tcpdump-cpu "$support_cpu" --tcpdump-user "$capture_user" \
    --rtpengine-threads 4 --capture sip --rtp-capture sample --rtp-sample-seconds 1.2 \
    --keep-full-pcap --exploration --out "$scratch/bridge"
