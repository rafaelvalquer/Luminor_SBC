#!/usr/bin/env bash
# EXP-RTP-014 v2b: batching adaptativo com orcamento de latencia (200 us),
# incluindo carga baixa real (sender limitado a 50k pps).
# Uso: bash run_adaptive_v2b_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/syscall-batching/udp_syscall_bench_adaptive_v2b_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/syscall-batching/bench/udp_syscall_bench.c
gcc -O2 -pthread -o /tmp/udp_syscall_bench "$SRC"

echo "senders,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,tsc_per_pkt,tsc_ghz,mode,batch_mean,batch_final,lat_target_us,rate_pps" > "$OUT"

COMMON="--seconds 3 --reps 5 --fwd-cpu 0 --snd-cpu 2 --sink-cpu 20"

# carga baixa real: 1 sender limitado a 50k pps (forwarder ocioso entre lotes)
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 1 --rate-pps 50000 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 1 --rate-pps 50000 >> "$OUT"

# carga saturada: 8 senders
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 8 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 8 >> "$OUT"

echo "concluido: $OUT"
