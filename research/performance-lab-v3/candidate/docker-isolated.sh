#!/usr/bin/env bash
set -euo pipefail
umask 077

profile=${1:?informe standard-c16 ou bridge}
if [[ $profile == standard-c16 && $# == 1 ]]; then
    calls=16
    caps=4
    window=30
    mode_args=(--mode standard --rtpengine-threads 4 --rtpengine-poller-size 128
        --rc2-lib /codec/libbcg729.so.0 --g729-lib /codec/libbcg729.so.0)
elif [[ $profile == bridge && $# == 4 ]]; then
    calls=$2
    window=$3
    instances=$4
    [[ $calls =~ ^[1-9][0-9]{0,3}$ && $window =~ ^[1-9][0-9]{1,3}$ && $instances =~ ^[12]$ ]]
    ((calls <= 4000 && calls % 4 == 0 && window >= 30 && window <= 300))
    caps=10
    mode_args=(--mode bridge --p4-instances "$instances")
else
    printf '%s\n' 'Uso: docker-isolated.sh standard-c16 | bridge CHAMADAS JANELA INSTÂNCIAS' >&2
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
exec taskset -c 14 python3 -B -c '
from pathlib import Path
import runpy
import shutil
import sys

sys.argv = sys.argv[1:]
sys.path.insert(0, str(Path(sys.argv[0]).parent))
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    scratch = Path("/scratch/bridge")
    if scratch.is_dir():
        shutil.copytree(scratch, "/evidence/bridge")
' /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /runtime --compile-trunks /repo/engines/opensips/compile-trunks.py --sipp /usr/bin/sipp \
    --machine ryzen-docker-wsl2 --run-id "$profile-c$calls" \
    --calls "$calls" --caps "$caps" --window "$window" --settle 5 --sbc-cpus 16,18,20,22 \
    --gen-cpus 24,26,28,30 --tcpdump-cpu 14 --tcpdump-user root \
    --sipp-no-stdin --capture sip --keep-full-pcap --rtp-capture sample \
    --rtp-sample-seconds 1.2 --rtp-sample-count 3 --strict-measurement --exploration \
    "${mode_args[@]}" --out /scratch/bridge
