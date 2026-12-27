#!/usr/bin/env bash
set -euo pipefail
umask 077

profile=${1:?informe o perfil de mídia}
quiet=${LUMINOR_DOCKER_P4_RTP_QUIET:-0}
[[ $quiet == 0 || ( $quiet == 1 && $profile == bridge && ${LUMINOR_DOCKER_WIRE:-0} == 1 ) ]]
sbc_cpu_count=${LUMINOR_DOCKER_RC2_SBC_CPU_COUNT:-4}
sbc_cpus=16,18,20,22
gen_cpus=24,26,28,30
capture_cpu=14
case "$sbc_cpu_count" in
    4) ;;
    8)
        if [[ $profile != standard && $profile != luminor ]]; then
            printf '%s\n' 'O orçamento RC.2 de 8 vCPUs exige o perfil standard ou luminor.' >&2
            exit 2
        fi
        sbc_cpus=0,2,4,6,16,18,20,22
        ;;
    *) printf '%s\n' 'O orçamento RC.2 deve ser de 4 ou 8 vCPUs.' >&2; exit 2 ;;
esac
codec_variant=
if [[ $profile == standard-c16 && $# == 1 ]]; then
    calls=16
    caps=4
    window=30
    codec_variant=reference
    codec_library=/codec/libbcg729.so.0
    mode_args=(--mode standard --rtpengine-threads 4 --rtpengine-poller-size 128
        --rc2-lib "$codec_library" --g729-lib /codec/libbcg729.so.0)
elif [[ $# == 4 && ( $profile == standard || $profile == luminor ) ]]; then
    calls=$2
    window=$3
    poller_size=$4
    [[ ${LUMINOR_DOCKER_WIRE:-0} == 0 && $calls =~ ^[1-9][0-9]{0,3}$ && $window =~ ^[1-9][0-9]{1,3}$ ]]
    ((calls <= 4000 && window >= 30 && window <= 1800))
    case "$poller_size" in
        16|32|64|128|256) ;;
        *) printf '%s\n' 'O tamanho de poller deve ser 16, 32, 64, 128 ou 256.' >&2; exit 2 ;;
    esac
    caps=10
    if ((calls == 16)); then caps=4; fi
    codec_variant=reference
    codec_library=/codec/libbcg729.so.0
    if [[ $profile == luminor ]]; then
        codec_variant=optimized
        codec_library=/codec-engine/libbcg729.so.0
    fi
    mode_args=(--mode "$profile" --rtpengine-threads "$sbc_cpu_count" --rtpengine-poller-size "$poller_size"
        --rc2-lib "$codec_library" --g729-lib /codec/libbcg729.so.0)
elif [[ $# == 4 && ( $profile == bridge || $profile == passthrough_g711 || $profile == passthrough_g729 ) ]]; then
    calls=$2
    window=$3
    instances=$4
    [[ $calls =~ ^[1-9][0-9]{0,3}$ && $window =~ ^[1-9][0-9]{1,3}$ && $instances =~ ^[12]$ ]]
    ((calls <= 4000 && calls % 4 == 0 && window >= 30 && window <= 1800))
    caps=10
    mode_args=(--mode "$profile" --p4-instances "$instances")
    if [[ $quiet == 1 ]]; then mode_args+=(--p4-rtp-quiet); fi
else
    printf '%s\n' 'Uso: docker-isolated.sh PERFIL CHAMADAS JANELA INSTÂNCIAS_OU_TAMANHO_POLLER' >&2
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
if [[ -n $codec_variant ]]; then
    PYTHONPATH=/repo/research/performance-lab-v3/candidate python3 -B - "$codec_variant" "$codec_library" \
        "$sbc_cpus" "$gen_cpus" "$capture_cpu" <<'PY'
import json
import os
from pathlib import Path
import sys
from run import RC2_SHA256, digest

variant, selected, sbc, generator, capture = sys.argv[1:]
for name, path in (("reference", Path("/codec/libbcg729.so.0")), (variant, Path(selected))):
    if not path.is_file() or digest(path) != RC2_SHA256[name]:
        raise SystemExit(f"Biblioteca RC.2 {name} ausente ou divergente: {path}")

allowed = os.sched_getaffinity(0)
topology = {}
for role, cpus in (("sbc", sbc), ("gen", generator), ("sip_rtp_capture", capture)):
    for cpu in map(int, cpus.split(",")):
        if cpu in topology or cpu not in allowed:
            raise SystemExit(f"vCPU {cpu} duplicada ou fora da afinidade efetiva.")
        root = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
        topology[cpu] = {"role": role, "smt": (root / "thread_siblings_list").read_text().strip(),
                         "core": int((root / "core_id").read_text()),
                         "package": int((root / "physical_package_id").read_text())}
if len({row["smt"] for row in topology.values()}) != len(topology):
    raise SystemExit("As vCPUs do SBC, do gerador e da captura devem estar em grupos SMT distintos.")
with Path("/evidence/cpu-topology.json").open("x") as output:
    json.dump({"cpus_allowed": sorted(allowed), "cpus": topology}, output, indent=2)
    output.write("\n")
PY
fi
exec taskset -c "$capture_cpu" python3 -B /repo/research/performance-lab-v3/candidate/docker-run.py \
    /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /runtime --compile-trunks /repo/engines/opensips/compile-trunks.py --sipp /usr/bin/sipp \
    --machine ryzen-docker-wsl2 --run-id "$profile-c$calls" \
    --calls "$calls" --caps "$caps" --window "$window" --settle 5 --sbc-cpus "$sbc_cpus" \
    --gen-cpus "$gen_cpus" --tcpdump-cpu "$capture_cpu" --tcpdump-user root \
    --sipp-no-stdin --capture sip --keep-full-pcap --rtp-capture sample \
    --rtp-sample-seconds 1.2 --rtp-sample-count 3 --strict-measurement --exploration \
    "${mode_args[@]}" --out /scratch/bridge
