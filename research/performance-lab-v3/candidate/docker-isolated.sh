#!/usr/bin/env bash
set -euo pipefail
umask 077

profile=${1:?informe standard-c16, bridge, passthrough_g711 ou passthrough_g729}
machine=${LUMINOR_LAB_MACHINE:-ryzen-docker-wsl2}
[[ $machine == ryzen-docker-wsl2 || $machine == ryzen-wsl2-native ]]
quiet=${LUMINOR_DOCKER_P4_RTP_QUIET:-0}
sample_guard=${LUMINOR_DOCKER_P4_SAMPLE_GUARD:-0}
rtp_sample_packets=${LUMINOR_DOCKER_RTP_SAMPLE_PACKETS:-800000}
[[ $rtp_sample_packets =~ ^[1-9][0-9]{5,6}$ ]]
((rtp_sample_packets >= 800000 && rtp_sample_packets <= 2000000))
port_reserve=${LUMINOR_DOCKER_P4_PORT_RESERVE_PCT:-}
rc1_ports=${LUMINOR_DOCKER_P4_RC1_PORTS:-0}
rc1_mi=${LUMINOR_DOCKER_P4_RC1_MI_MODULE:-}
shard_count=${LUMINOR_DOCKER_P4_SHARD_COUNT:-4}
full=${LUMINOR_DOCKER_P4_FULL:-0}
sipp_sha256=${LUMINOR_DOCKER_SIPP_SHA256:-}
sched_diagnostic=${LUMINOR_DOCKER_SCHED_DIAGNOSTIC:-0}
sched_profile=${LUMINOR_DOCKER_SCHED_PROFILE:-}
rotate_relay_cpus=${LUMINOR_DOCKER_ROTATE_RELAY_CPUS:-0}
cpu_occupancy=${LUMINOR_DOCKER_SCHED_CPU_OCCUPANCY:-0}
sched_rtp_sample=${LUMINOR_DOCKER_SCHED_RTP_SAMPLE:-0}
udp_stage_diagnostic=${LUMINOR_DOCKER_UDP_STAGE_DIAGNOSTIC:-0}
udp_stage_records=${LUMINOR_DOCKER_UDP_STAGE_RECORDS:-}
if [[ -n $udp_stage_records ]]; then
    [[ $udp_stage_diagnostic == 1 && $udp_stage_records =~ ^[1-9][0-9]{3,5}$ ]]
    ((udp_stage_records >= 8192 && udp_stage_records <= 131072))
fi
sip_order=${LUMINOR_DOCKER_SIP_PROCESS_ORDER:-0}
early_ingress=${LUMINOR_DOCKER_CLOCK_EARLY_INGRESS:-0}
[[ $sip_order == 0 || $sip_order == 1 ]]
[[ $sched_diagnostic == 0 || $sched_diagnostic == 1 ]]
[[ $rotate_relay_cpus == 0 || ( $rotate_relay_cpus == 1 && $sched_diagnostic == 1 ) ]]
[[ $cpu_occupancy == 0 || ( $cpu_occupancy == 1 && $sched_diagnostic == 1 ) ]]
[[ $sched_rtp_sample == 0 || ( $sched_rtp_sample =~ ^[123]$ && $sched_diagnostic == 1 ) ]]
[[ $udp_stage_diagnostic == 0 || $udp_stage_diagnostic == 1 ]]
[[ $quiet == 0 || ( $quiet == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
[[ $sample_guard == 0 || ( $sample_guard == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
[[ -z $port_reserve || $profile != standard-c16 ]]
[[ $rc1_ports == 0 || ( $rc1_ports == 1 && $machine == ryzen-wsl2-native && $profile == passthrough_g729 ) ]]
[[ $shard_count == 4 || ( $shard_count == 8 && $profile != standard-c16 ) ]]
[[ $full == 0 || ( $full == 1 && $profile != standard-c16 && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
if [[ -n $sipp_sha256 ]]; then
    [[ $full == 1 && $sipp_sha256 =~ ^[a-f0-9]{64}$ ]]
    printf '%s  /usr/bin/sipp\n' "$sipp_sha256" | sha256sum --strict --check -
fi
if [[ -n $sched_profile ]] &&
   [[ $sched_profile != g729-c2000 || $early_ingress != passive-c2000 || $sched_diagnostic != 1 ||
      $sched_rtp_sample != 1 || $cpu_occupancy != 1 || $rotate_relay_cpus != 0 ]]; then
    printf '%s\n' 'O tracefs G.729 c2000 exige o tap passivo, ocupação de CPU e o primeiro recorte na afinidade padrão.' >&2
    exit 2
fi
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
    cdr_nice=${LUMINOR_DOCKER_P4_CDR_NICE:-0}
    if [[ $cdr_nice != 0 ]]; then
        [[ $cdr_nice == 5 && $full == 1 && $profile == passthrough_g729 && $instances == 4 &&
            $caps == 10 && ( $sched_diagnostic == 0 || $sched_profile == g729-c2000 ) ]]
        mode_args+=(--p4-cdr-nice "$cdr_nice")
    fi
    if [[ $rc1_ports == 1 ]]; then mode_args+=(--p4-rc1-ports); fi
    if [[ -n $rc1_mi ]]; then
        [[ $rc1_ports == 1 && $rc1_mi == /scratch/mi_datagram.so ]]
        mode_args+=(--p4-rc1-mi-module "$rc1_mi")
    fi
    if [[ -n $port_reserve ]]; then mode_args+=(--p4-port-reserve-pct "$port_reserve"); fi
    if [[ $quiet == 1 ]]; then mode_args+=(--p4-rtp-quiet); fi
    if [[ $sample_guard == 1 ]]; then mode_args+=(--p4-sample-guard); fi
else
    printf '%s\n' 'Uso: docker-isolated.sh standard-c16 | {bridge,passthrough_g711,passthrough_g729} CHAMADAS JANELA INSTÂNCIAS [CAPS]' >&2
    exit 2
fi

if [[ $early_ingress == passive-c2000 ]]; then
    if [[ $machine != ryzen-wsl2-native || $profile != passthrough_g729 || $full != 1 || $rc1_ports != 1 ||
        $rc1_mi != /scratch/mi_datagram.so || $calls != 2000 || $window != 300 || $instances != 4 || $caps != 10 ||
        $shard_count != 4 || $cdr_nice != 5 || $rtp_sample_packets != 2000000 || $sample_guard != 1 || $quiet != 1 ||
        $sip_order != 0 || ( $sched_diagnostic != 0 && $sched_profile != g729-c2000 ) ||
        $udp_stage_diagnostic != 0 || -n $port_reserve ||
        ${LUMINOR_DOCKER_NG_DIAGNOSTIC:-0} != 0 || ${LUMINOR_DOCKER_CLOCK_CONTROL:-0} != 1 ]]; then
        printf '%s\n' 'O tap passivo só está disponível no perfil nativo G.729 RC.1 c2000/300 s selado.' >&2
        exit 2
    fi
elif [[ $early_ingress != 0 && ! ( $early_ingress == 1 && $sip_order == 1 &&
    $machine == ryzen-wsl2-native && $profile == passthrough_g729 && $full == 1 && $rc1_ports == 1 &&
    $rc1_mi == /scratch/mi_datagram.so && $calls == 32 && $window == 30 &&
    $instances == 4 && $caps == 10 && $shard_count == 4 && $cdr_nice == 5 ) ]]; then
    printf '%s\n' 'O tap antecipado só está disponível no canário G.729 RC.1 selado.' >&2
    exit 2
fi

if [[ $udp_stage_diagnostic == 1 ]]; then
    if [[ $full != 1 || $sample_guard != 1 || $sched_diagnostic != 1 ||
        $sched_rtp_sample != 1 || $instances != 4 || $caps != 10 || $rotate_relay_cpus != 0 ||
        ( ! ( $profile == bridge && $calls == 32 && $window == 30 ) &&
          ! ( $profile == passthrough_g729 && ( ( $calls == 32 && $window == 30 ) ||
                                               ( $calls == 640 && $window == 90 ) ) ) ) ]]; then
        printf '%s\n' 'A sonda UDP exige SBC completo 4×1 a 10 CAPS, afinidade padrão, guardas e tracefs no primeiro recorte. Use Bridge c32/30 s ou G.729 c32/30 s ou c640/90 s.' >&2
        exit 2
    fi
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

launch=()
if [[ $udp_stage_diagnostic == 1 ]]; then
    udp_stage_library=/clock-bin/bridge-udp-stage.so
    cc -std=c11 -O2 -Wall -Wextra -Werror -fPIC -shared \
        /repo/research/performance-lab-v3/native-rtp/bridge_udp_stage.c -o "$udp_stage_library" -ldl
    chmod 0555 "$udp_stage_library"
    mode_args+=(--bridge-udp-stage-so "$udp_stage_library")
    if [[ -n $udp_stage_records ]]; then
        mode_args+=(--bridge-udp-stage-records "$udp_stage_records")
    fi
fi
if [[ $sip_order == 1 ]]; then
    [[ $full == 1 && $instances == 4 && $caps == 10 && $sched_diagnostic == 0 && $udp_stage_diagnostic == 0 &&
        ${LUMINOR_DOCKER_NG_DIAGNOSTIC:-0} == 0 && ${LUMINOR_DOCKER_CLOCK_CONTROL:-0} == 1 ]]
    if [[ $profile == bridge ]]; then
        ((calls <= 752 && window <= 120))
    else
        [[ $machine == ryzen-wsl2-native && $profile == passthrough_g729 && $rc1_ports == 1 &&
            $rc1_mi == /scratch/mi_datagram.so && $calls == 32 && $window == 30 && $shard_count == 4 ]]
    fi
    library=/clock-bin/sip-process-order.so
    cc -O2 -Wall -Wextra -Werror -fPIC -shared /repo/research/performance-lab-v3/candidate/sip_process_order.c -o "$library" -ldl
    chmod 0555 "$library"
    mode_args+=(--sip-process-order "$library")
fi
if [[ $sched_diagnostic == 1 ]]; then
    [[ $full == 1 && ( $profile == bridge || $udp_stage_diagnostic == 1 || $sched_profile == g729-c2000 ) &&
        $caps == 10 && ${LUMINOR_DOCKER_CLOCK_CONTROL:-0} == 1 ]]
    if [[ $sched_profile != g729-c2000 ]]; then
        ((calls <= 752 && window <= 120))
    fi
    if [[ $rotate_relay_cpus == 1 ]]; then
        [[ $instances == 4 ]]
        mode_args+=(--p4-rotate-relay-cpus)
    fi
    trace_buffer_kib=4096
    if [[ $cpu_occupancy == 1 ]]; then
        [[ $instances == 4 ]]
        mode_args+=(--bridge-sched-cpu-occupancy)
        trace_buffer_kib=8192
    fi
    if [[ $sched_rtp_sample != 0 ]]; then
        mode_args+=(--bridge-sched-rtp-sample "$sched_rtp_sample")
    fi
    tracefs=/clock-bin/tracefs
    helper=/clock-bin/trace-tid
    instance=luminor_bridge_$(od -An -N6 -tx1 /dev/urandom | tr -d '[:space:]')
    printf '{"kind":"p4-sched-diagnostic","tracefs_instance":"%s"}\n' "$instance" > /evidence/sched-diagnostic.json
    cc -std=c11 -O2 -Wall -Wextra -Werror /repo/research/performance-lab-v3/network/virtio_sched_tid.c -o "$helper"
    mkdir "$tracefs"
    mode_args+=(--bridge-engine-sched "$tracefs" "$helper" "$instance" --bridge-sched-buffer-kib "$trace_buffer_kib")
    launch=(unshare --mount --propagation private /bin/bash -ec '
        tracefs=$1
        shift
        mount -t tracefs -o nosuid,nodev,noexec tracefs "$tracefs"
        exec "$@"
    ' tracefs-launch "$tracefs")
fi

export PYTHONDONTWRITEBYTECODE=1
PYTHONPATH=/repo/research/performance-lab-v3/candidate python3 -B -c 'from pathlib import Path; from run import runtime_manifest; runtime_manifest(Path("/runtime"))'
exec "${launch[@]}" taskset -c 14 python3 -B /repo/research/performance-lab-v3/candidate/docker-run.py \
    /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /runtime --compile-trunks /repo/engines/opensips/compile-trunks.py --sipp /usr/bin/sipp \
    --machine "$machine" --run-id "$profile-c$calls" \
    --calls "$calls" --caps "$caps" --window "$window" --settle 5 --sbc-cpus 16,18,20,22 \
    --gen-cpus 24,26,28,30 --tcpdump-cpu 14 --tcpdump-user root \
    --sipp-no-stdin --capture sip --keep-full-pcap --rtp-capture sample \
    --rtp-sample-seconds 1.2 --rtp-sample-count 3 --rtp-sample-packets "$rtp_sample_packets" \
    --strict-measurement --exploration \
    "${mode_args[@]}" --out /scratch/bridge
