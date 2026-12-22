#!/usr/bin/env bash
# EXP-RTP-014 v2: batching adaptativo com orcamento de latencia (200 us).
# Compara carga baixa (1 sender) e saturada (8 senders) contra lote fixo 16.
# Uso: bash run_adaptive_v2_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/syscall-batching/udp_syscall_bench_adaptive_v2_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/syscall-batching/bench/udp_syscall_bench.c
gcc -O2 -pthread -o /tmp/udp_syscall_bench "$SRC"

echo "senders,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,tsc_per_pkt,tsc_ghz,mode,batch_mean,batch_final,lat_target_us" > "$OUT"

COMMON="--seconds 3 --reps 5 --fwd-cpu 0 --snd-cpu 2 --sink-cpu 20"

# carga baixa: 1 sender (nao satura o forwarder)
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 1 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 1 >> "$OUT"

# carga saturada: 8 senders
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 8 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 8 >> "$OUT"

echo "concluido: $OUT"
