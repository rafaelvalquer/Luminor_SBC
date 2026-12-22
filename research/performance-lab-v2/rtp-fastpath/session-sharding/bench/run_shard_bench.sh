#!/usr/bin/env bash
# Executa o teste de sharding de sessoes (EXP-RTP-006).
# Uso: bash run_shard_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/session-sharding/shard_bench_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/session-sharding/bench/shard_bench.c
gcc -O2 -o /tmp/shard_bench "$SRC"
/tmp/shard_bench > "$OUT"

echo "concluido: $OUT"
