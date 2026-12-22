#!/usr/bin/env bash
# Compara afinidade: nucleos fisicos distintos vs irmaos SMT (EXP-RTP-008).
# Uso: bash run_affinity_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/affinity/queue_affinity_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/queues/bench/queue_bench.c
gcc -O2 -pthread -o /tmp/queue_bench "$SRC"

{
  echo "== irmaos SMT =="
  for c in 2 3 20 21; do
    echo "cpu$c: $(cat /sys/devices/system/cpu/cpu$c/topology/thread_siblings_list 2>/dev/null || echo n/a)"
  done
} | tee "$(dirname "$OUT")/affinity_env.txt"

echo "queue,producers,consumers,rep,ops,mops,p50_cyc,p99_cyc,tsc_ghz,prod_base,cons_base" > "$OUT"

# throughput: SPSC e mutex em nucleos distintos (2->20) e em irmaos SMT (2->3)
/tmp/queue_bench --queue spsc  --producers 1 --consumers 1 --seconds 2 --reps 5 --prod-base 2 --cons-base 20 >> "$OUT"
/tmp/queue_bench --queue spsc  --producers 1 --consumers 1 --seconds 2 --reps 5 --prod-base 2 --cons-base 3  >> "$OUT"
/tmp/queue_bench --queue mutex --producers 1 --consumers 1 --seconds 2 --reps 5 --prod-base 2 --cons-base 20 >> "$OUT"
/tmp/queue_bench --queue mutex --producers 1 --consumers 1 --seconds 2 --reps 5 --prod-base 2 --cons-base 3  >> "$OUT"

# latencia ping-pong nos dois modos de afinidade
/tmp/queue_bench --queue spsc --producers 1 --consumers 1 --latency 1 --reps 3 --prod-base 2 --cons-base 20 >> "$OUT"
/tmp/queue_bench --queue spsc --producers 1 --consumers 1 --latency 1 --reps 3 --prod-base 2 --cons-base 3  >> "$OUT"

echo "concluido: $OUT"
