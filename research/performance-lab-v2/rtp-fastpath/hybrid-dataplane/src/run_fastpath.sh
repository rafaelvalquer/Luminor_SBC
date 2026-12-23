#!/usr/bin/env bash
# Compila e executa o prototipo do nucleo do Fast Path (EXP-RTP-015).
# Uso: bash run_fastpath.sh [dir_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/hybrid-dataplane}"
mkdir -p "$OUT"

SRC=$LAB/rtp-fastpath/hybrid-dataplane/src/fastpath.c
gcc -O2 -pthread -o /tmp/fastpath "$SRC"

/tmp/fastpath test | tee "$OUT/fastpath_test.txt"

/tmp/fastpath bench 3 > "$OUT/fastpath_bench_raw.csv"
/tmp/fastpath udp 5 > "$OUT/fastpath_udp_raw.csv"

echo "concluido: $OUT"
