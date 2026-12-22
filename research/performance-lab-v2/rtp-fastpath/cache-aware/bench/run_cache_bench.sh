#!/usr/bin/env bash
# Executa o microbenchmark de layout de sessao RTP (EXP-RTP-005).
# Uso: bash run_cache_bench.sh [arquivo_csv_saida]
set -euo pipefail

LAB=/work/research/performance-lab-v2
OUT="${1:-$LAB/results/cache-aware/cache_bench_raw.csv}"
mkdir -p "$(dirname "$OUT")"

SRC=$LAB/rtp-fastpath/cache-aware/bench/cache_bench.c
gcc -O2 -o /tmp/cache_bench "$SRC"

cat > /tmp/sz.c <<'EOF'
#include <stdint.h>
#include <stdio.h>
typedef struct { uint64_t key; uint32_t ssrc, seq, ts; uint32_t pkts, bytes; uint32_t jitter, last_ts; uint32_t loss, codec; uint32_t pad[4]; } aos_t;
typedef struct { uint64_t key; uint32_t ssrc, seq, ts; uint32_t pad; } hot_t;
typedef struct { uint32_t pkts, bytes; uint32_t jitter, last_ts; uint32_t loss, codec; uint32_t pad[2]; } cold_t;
int main(void) { printf("sizeof aos=%zu hot=%zu cold=%zu\n", sizeof(aos_t), sizeof(hot_t), sizeof(cold_t)); return 0; }
EOF
gcc -o /tmp/sz /tmp/sz.c
/tmp/sz | tee "$(dirname "$OUT")/cache_bench_sizes.txt"

/tmp/cache_bench --packets 20000000 --reps 5 > "$OUT"
echo "concluido: $OUT"
