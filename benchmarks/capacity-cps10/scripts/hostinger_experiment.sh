#!/bin/bash
# Executa uma rodada da campanha na Hostinger dentro de namespace de rede
# isolado (unshare -n), sem alterar interfaces, rotas ou firewall do host.
# Uso: bash hostinger_experiment.sh --machine hostinger --mode bridge ...
set -euo pipefail
if [[ -z "${CPS10_IN_NS:-}" ]]; then
    exec env CPS10_IN_NS=1 unshare -n bash "$0" "$@"
fi
ip link set lo up
ulimit -n 65535 2>/dev/null || true
exec python3 /tmp/luminor-cps10-src/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /tmp/luminor-25375d0-runtime \
    --compile-trunks /tmp/luminor-cps10-src/engines/opensips/compile-trunks.py \
    --sipp /tmp/luminor-cps10-gen/sipp \
    --sipp-lib-dir /tmp/luminor-cps10-gen/lib \
    --g729-lib /tmp/luminor-25375d0-runtime/lib/libbcg729.so.0 \
    "$@"
