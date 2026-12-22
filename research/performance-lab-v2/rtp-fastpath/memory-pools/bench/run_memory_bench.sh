#!/usr/bin/env bash
# Executa os microbenchmarks de copias de memoria e pools (EXP-RTP-003/004).
# Uso: bash run_memory_bench.sh [diretorio_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUTDIR="${1:-$LAB/results/memory}"
mkdir -p "$OUTDIR"

gcc -O2 -o /tmp/copy_bench "$LAB/rtp-fastpath/memory-pools/bench/copy_bench.c"
gcc -O2 -pthread -o /tmp/pool_bench "$LAB/rtp-fastpath/memory-pools/bench/pool_bench.c"

/tmp/copy_bench --packets 50000000 --reps 5 > "$OUTDIR/copy_bench_raw.csv"
/tmp/pool_bench --ops 5000000 --reps 5 > "$OUTDIR/pool_bench_raw.csv"

echo "concluido: $OUTDIR"
