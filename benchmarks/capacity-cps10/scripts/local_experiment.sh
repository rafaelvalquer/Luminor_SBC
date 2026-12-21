#!/bin/bash
set -euo pipefail
# Executa uma rodada local (Ryzen/Docker) em container sem rota padrão.
# Uso: docker run ... /repo/benchmarks/capacity-cps10/scripts/local_experiment.sh --machine ryzen ...
ip link set lo up
for a in 192.168.56.10 192.168.56.20 192.168.56.30; do
    ip addr add "$a/32" dev lo 2>/dev/null || true
done
exec python3 /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /assets \
    --compile-trunks /repo/engines/opensips/compile-trunks.py \
    --sipp /usr/bin/sipp \
    "$@"
