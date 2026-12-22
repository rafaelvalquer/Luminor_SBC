#!/usr/bin/env bash
# Executa o microbenchmark de filas (EXP-RTP-007) dentro de container Linux.
# Uso: bash run_queue_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/queues/queue_bench_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/queues/bench/queue_bench.c
gcc -O2 -pthread -o /tmp/queue_bench "$SRC"

echo "queue,producers,consumers,rep,ops,mops,p50_cyc,p99_cyc,tsc_ghz" > "$OUT"

# throughput (1P/1C e 4P/4C)
/tmp/queue_bench --queue spsc  --producers 1 --consumers 1 --seconds 2 --reps 5 >> "$OUT"
/tmp/queue_bench --queue mutex --producers 1 --consumers 1 --seconds 2 --reps 5 >> "$OUT"
/tmp/queue_bench --queue mpmc  --producers 1 --consumers 1 --seconds 2 --reps 5 >> "$OUT"
/tmp/queue_bench --queue mutex --producers 4 --consumers 4 --seconds 2 --reps 5 >> "$OUT"
/tmp/queue_bench --queue mpmc  --producers 4 --consumers 4 --seconds 2 --reps 5 >> "$OUT"

# latencia ping-pong (1P/1C)
/tmp/queue_bench --queue spsc  --producers 1 --consumers 1 --latency 1 --reps 3 >> "$OUT"
/tmp/queue_bench --queue mutex --producers 1 --consumers 1 --latency 1 --reps 3 >> "$OUT"

echo "concluido: $OUT"
