#!/usr/bin/env bash
# EXP-RTP-014 v3: mede o atraso por pacote (chegada kernel -> envio) com SO_TIMESTAMPNS,
# comparando lote fixo 16 e adaptativo com orcamento de 200 us em carga baixa e saturada.
# Uso: bash run_latency_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/syscall-batching/udp_syscall_bench_latency_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/syscall-batching/bench/udp_syscall_bench.c
gcc -O2 -pthread -o /tmp/udp_syscall_bench "$SRC"

echo "senders,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,tsc_per_pkt,tsc_ghz,mode,batch_mean,batch_final,lat_target_us,rate_pps,p50_us,p99_us" > "$OUT"

COMMON="--seconds 3 --reps 5 --fwd-cpu 0 --snd-cpu 2 --sink-cpu 20"

# carga baixa: 50k pps
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 1 --rate-pps 50000 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 1 --rate-pps 50000 >> "$OUT"

# saturado: 8 senders
/tmp/udp_syscall_bench --batch 16 $COMMON --senders 8 >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 --lat-target-us 200 $COMMON --senders 8 >> "$OUT"

echo "concluido: $OUT"
