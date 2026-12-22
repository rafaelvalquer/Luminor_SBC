#!/usr/bin/env bash
# Compara batching adaptativo (AIMD) com lotes fixos no microbenchmark UDP (EXP-RTP-014).
# Uso: bash run_adaptive_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/syscall-batching/udp_syscall_bench_adaptive_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/syscall-batching/bench/udp_syscall_bench.c
gcc -O2 -pthread -o /tmp/udp_syscall_bench "$SRC"

COMMON="--seconds 3 --reps 5 --senders 8 --fwd-cpu 0 --snd-cpu 2 --sink-cpu 20"

echo "senders,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,tsc_per_pkt,tsc_ghz,mode,batch_mean,batch_final" > "$OUT"

# referencias fixas executadas na mesma sessao para comparacao justa
for b in 8 16 32; do
  /tmp/udp_syscall_bench --batch "$b" $COMMON >> "$OUT"
done

# adaptativo: faixa ampla (1..32) e faixa do joelho (8..32)
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 1 --batch-max 32 $COMMON >> "$OUT"
/tmp/udp_syscall_bench --batch 8 --adaptive 1 --batch-min 8 --batch-max 32 $COMMON >> "$OUT"

echo "concluido: $OUT"
