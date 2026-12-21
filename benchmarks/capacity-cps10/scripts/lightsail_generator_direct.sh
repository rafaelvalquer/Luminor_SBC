#!/bin/bash
# Executa a qualificacao direta do gerador (UAC->UAS sem SBC) na AWS
# Lightsail dentro de namespace de rede isolado (unshare -n via sudo -n).
set -euo pipefail
if [[ -z "${CPS10_IN_NS:-}" ]]; then
    exec sudo -n env CPS10_IN_NS=1 unshare -n bash "$0" "$@"
fi
ip link set lo up
ulimit -n 65535 2>/dev/null || true
export LD_LIBRARY_PATH="/var/tmp/luminor-cps10/bundle/gen/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec python3 /var/tmp/luminor-cps10/src/benchmarks/capacity-cps10/generator/generator_direct.py \
    --sipp /var/tmp/luminor-cps10/bundle/gen/sipp \
    --g729-lib /var/tmp/luminor-cps10/runtime/lib/libbcg729.so.0 \
    "$@"
