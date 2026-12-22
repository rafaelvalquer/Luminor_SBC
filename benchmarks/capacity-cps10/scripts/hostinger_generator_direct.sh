#!/bin/bash
# Executa a qualificacao direta do gerador SIPp na Hostinger em namespace
# de rede isolado (unshare -n).
set -euo pipefail
if [[ -z "${CPS10_IN_NS:-}" ]]; then
    exec env CPS10_IN_NS=1 unshare -n bash "$0" "$@"
fi
ip link set lo up
ulimit -n 65535 2>/dev/null || true
export LD_LIBRARY_PATH="/tmp/luminor-cps10-gen/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec python3 /tmp/luminor-cps10-src/benchmarks/capacity-cps10/generator/generator_direct.py \
    --sipp /tmp/luminor-cps10-gen/sipp \
    --g729-lib /tmp/luminor-25375d0-runtime/lib/libbcg729.so.0 \
    "$@"
