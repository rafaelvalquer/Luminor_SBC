#!/bin/bash
# Executa uma rodada da campanha na AWS Lightsail dentro de namespace de
# rede isolado (unshare -n como root via sudo -n), sem alterar interfaces,
# rotas, SSH, firewall ou servicos do host.
# Uso: bash lightsail_experiment.sh --machine lightsail --mode bridge ...
set -euo pipefail
if [[ -z "${CPS10_IN_NS:-}" ]]; then
    exec sudo -n env CPS10_IN_NS=1 unshare -n bash "$0" "$@"
fi
ip link set lo up
ulimit -n 65535 2>/dev/null || true
exec python3 /var/tmp/luminor-cps10/src/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /var/tmp/luminor-cps10/runtime \
    --compile-trunks /var/tmp/luminor-cps10/src/engines/opensips/compile-trunks.py \
    --sipp /var/tmp/luminor-cps10/bundle/gen/sipp \
    --sipp-lib-dir /var/tmp/luminor-cps10/bundle/gen/lib \
    --g729-lib /var/tmp/luminor-cps10/runtime/lib/libbcg729.so.0 \
    "$@"
