#!/usr/bin/env bash
# Compara recepcao UDP via io_uring com recvmmsg (EXP-RTP-009).
# Requer container com --security-opt seccomp=unconfined.
# Uso: bash run_uring_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/io-uring/uring_udp_bench_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/io-uring/bench/uring_udp_bench.c
gcc -O2 -pthread -o /tmp/uring_udp_bench "$SRC"

echo "mode,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps" > "$OUT"
COMMON="--seconds 3 --reps 5 --senders 8"

/tmp/uring_udp_bench --mode mmsg  --batch 16 $COMMON >> "$OUT"
/tmp/uring_udp_bench --mode mmsg  --batch 32 $COMMON >> "$OUT"
/tmp/uring_udp_bench --mode uring --batch 16 $COMMON >> "$OUT"
/tmp/uring_udp_bench --mode uring --batch 32 $COMMON >> "$OUT"
/tmp/uring_udp_bench --mode uring --batch 64 $COMMON >> "$OUT"

echo "concluido: $OUT"
