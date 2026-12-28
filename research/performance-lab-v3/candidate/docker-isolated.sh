#!/usr/bin/env bash
set -euo pipefail
umask 077

profile=${1:?informe standard-c16, bridge, passthrough_g711 ou passthrough_g729}
quiet=${LUMINOR_DOCKER_P4_RTP_QUIET:-0}
sample_guard=${LUMINOR_DOCKER_P4_SAMPLE_GUARD:-0}
port_reserve=${LUMINOR_DOCKER_P4_PORT_RESERVE_PCT:-}
shard_count=${LUMINOR_DOCKER_P4_SHARD_COUNT:-4}
full=${LUMINOR_DOCKER_P4_FULL:-0}
sbc_vcpus=${LUMINOR_DOCKER_SBC_VCPUS:-4}
case $sbc_vcpus in
    4) sbc_cpus=16,18,20,22; gen_cpus=24,26,28,30 ;;
    8)
        [[ $full == 1 && $shard_count == 8 ]]
        sbc_cpus=0,2,16,18,20,22,24,26
        gen_cpus=28,30
        ;;
    *) exit 2 ;;
esac
[[ $quiet == 0 || ( $quiet == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
[[ $sample_guard == 0 || ( $sample_guard == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
[[ -z $port_reserve || $profile != standard-c16 ]]
[[ $shard_count == 4 || ( $shard_count == 8 && $profile != standard-c16 ) ]]
[[ $full == 0 || ( $full == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
if [[ $profile == standard-c16 && $# == 1 ]]; then
    calls=16
    caps=4
    window=30
    mode_args=(--mode standard --rtpengine-threads 4 --rtpengine-poller-size 128
        --rc2-lib /codec/libbcg729.so.0 --g729-lib /codec/libbcg729.so.0)
elif [[ ( $# == 4 || $# == 5 ) && ( $profile == bridge || $profile == passthrough_g711 || $profile == passthrough_g729 ) ]]; then
    calls=$2
    window=$3
    instances=$4
    caps=${5:-10}
    [[ $calls =~ ^[1-9][0-9]{0,3}$ && $window =~ ^[1-9][0-9]{1,3}$ && $instances =~ ^[124]$ && $caps =~ ^[1-9][0-9]{1,2}$ ]]
    ((calls >= shard_count && calls <= 4000 && calls % shard_count == 0 && window >= 30 && window <= 1800))
    mode_args=(--mode "$profile" --p4-instances "$instances" --shards "$shard_count")
    if [[ $full == 1 ]]; then mode_args+=(--p4-full-services); fi
    if [[ -n $port_reserve ]]; then mode_args+=(--p4-port-reserve-pct "$port_reserve"); fi
    if [[ $quiet == 1 ]]; then mode_args+=(--p4-rtp-quiet); fi
    if [[ $sample_guard == 1 ]]; then mode_args+=(--p4-sample-guard); fi
else
    printf '%s\n' 'Uso: docker-isolated.sh standard-c16 | {bridge,passthrough_g711,passthrough_g729} CHAMADAS JANELA INSTÂNCIAS [CAPS]' >&2
    exit 2
fi

[[ ! -e /evidence/bridge && ! -e /evidence/environment.txt && ! -e /scratch/bridge ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
ip link set lo up
{
    uname -a
    grep -E '^Cpus_allowed_list:' /proc/self/status
    for metric in cpu.max cpuset.cpus.effective memory.max; do
        if [[ -r /sys/fs/cgroup/$metric ]]; then printf '%s ' "$metric"; cat "/sys/fs/cgroup/$metric"; fi
    done
    ulimit -n
    df -h /scratch /evidence
} > /evidence/environment.txt

export PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=/repo/research/performance-lab-v3/candidate python3 -B -c 'from pathlib import Path; from run import runtime_manifest; runtime_manifest(Path("/runtime"))'
exec taskset -c 14 python3 -B /repo/research/performance-lab-v3/candidate/docker-run.py \
    /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /runtime --compile-trunks /repo/engines/opensips/compile-trunks.py --sipp /usr/bin/sipp \
    --machine ryzen-docker-wsl2 --run-id "$profile-c$calls" \
    --calls "$calls" --caps "$caps" --window "$window" --settle 5 --sbc-cpus "$sbc_cpus" \
    --gen-cpus "$gen_cpus" --tcpdump-cpu 14 --tcpdump-user root \
    --sipp-no-stdin --capture sip --keep-full-pcap --rtp-capture sample \
    --rtp-sample-seconds 1.2 --rtp-sample-count 3 --strict-measurement --exploration \
    "${mode_args[@]}" --out /scratch/bridge
