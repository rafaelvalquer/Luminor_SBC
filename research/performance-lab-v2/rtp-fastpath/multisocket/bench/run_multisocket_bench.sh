#!/usr/bin/env bash
# Executa o Luminor MultiSocket RTP Benchmark (EXP-RTP-016).
# Uso: bash run_multisocket_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/multisocket/multisocket_bench_raw.csv}"
mkdir -p "$(dirname "$OUT")"

ulimit -n 65535 2>/dev/null || true

SRC=$LAB/rtp-fastpath/multisocket/bench/multisocket_bench.c
gcc -O2 -pthread -o /tmp/multisocket_bench "$SRC"

/tmp/multisocket_bench --seconds 5 --senders 2 > "$OUT"

echo "concluido: $OUT"
