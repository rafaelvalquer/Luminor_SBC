#!/usr/bin/env bash
# Executa o microbenchmark de batching de syscalls UDP dentro de container Linux.
# Uso: bash run_bench.sh [arquivo_csv_saida] [numero_de_senders]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/syscall-batching/udp_syscall_bench_raw.csv}"
SENDERS="${2:-1}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/syscall-batching/bench/udp_syscall_bench.c
gcc -O2 -pthread -o /tmp/udp_syscall_bench "$SRC"

{
  echo "== ambiente =="
  uname -a
  gcc --version | head -1
  lscpu | grep -E 'Model name|CPU\(s\)|Thread|Core|Socket|NUMA|L1d|L2|L3'
  echo "== irmaos SMT (0..5) =="
  for c in 0 1 2 3 4 5; do
    echo "cpu$c: $(cat /sys/devices/system/cpu/cpu$c/topology/thread_siblings_list 2>/dev/null || echo n/a)"
  done
} | tee "$(dirname "$OUT")/udp_syscall_bench_env.txt"

echo "senders,batch,rep,forwarded,sent,duration_ns,ns_per_pkt,pps,tsc_per_pkt,tsc_ghz,mode,batch_mean,batch_final" > "$OUT"
for b in 1 2 4 8 16 32 64; do
  /tmp/udp_syscall_bench --batch "$b" --seconds 3 --reps 5 --senders "$SENDERS" \
    --fwd-cpu 0 --snd-cpu 2 --sink-cpu 20 >> "$OUT"
done

echo "concluido: $OUT (senders=$SENDERS)"
