#!/usr/bin/env bash
# Compara builds -O2, LTO e PGO no benchmark de filas SPSC (EXP-RTP-013).
# Uso: bash run_pgo_lto_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/pgo-lto/queue_pgo_lto_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/queues/bench/queue_bench.c
gcc --version | head -1 | tee "$(dirname "$OUT")/pgo_lto_env.txt"

# variantes de build
gcc -O2 -pthread -o /tmp/qb_base "$SRC"
gcc -O2 -flto -pthread -o /tmp/qb_lto "$SRC"

gcc -O2 -fprofile-generate -pthread -o /tmp/qb_pgo_gen "$SRC"
/tmp/qb_pgo_gen --queue spsc --producers 1 --consumers 1 --seconds 1 --reps 1 \
  --prod-base 2 --cons-base 20 > /dev/null
gcc -O2 -fprofile-use -fprofile-correction -Wno-missing-profile -pthread \
  -o /tmp/qb_pgo "$SRC"

echo "variant,queue,producers,consumers,rep,ops,mops,p50_cyc,p99_cyc,tsc_ghz,prod_base,cons_base" > "$OUT"
for v in base lto pgo; do
  /tmp/qb_$v --queue spsc --producers 1 --consumers 1 --seconds 2 --reps 5 \
    --prod-base 2 --cons-base 20 | sed "s/^/$v,/" >> "$OUT"
done

echo "concluido: $OUT"
