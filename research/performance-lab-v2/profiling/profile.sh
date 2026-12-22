#!/bin/bash
# Anexa perf ao rtpengine/opensips de um container de benchmark em execucao.
# Requer: container de destino com PID namespace compartilhado
#   (docker run --pid=container:<nome>) e --cap-add SYS_ADMIN.
# Uso: bash profile.sh [dir_saida] [segundos_record]
set -uo pipefail
OUT="${1:-/repo/research/performance-lab-v2/results/profiling}"
SECS="${2:-20}"
mkdir -p "$OUT"
sleep 30   # deixa a rodada aquecer/estabilizar

for proc in rtpengine opensips; do
    PID=$(pgrep -o "$proc" || true)
    if [ -z "${PID:-}" ]; then
        echo "$proc nao encontrado" | tee -a "$OUT/profile.log"
        continue
    fi
    echo "$proc pid=$PID" | tee -a "$OUT/profile.log"
    perf record -F 999 -g --call-graph dwarf -o "/tmp/perf-$proc.data" \
        -p "$PID" -- sleep "$SECS" >> "$OUT/profile.log" 2>&1
    perf report --stdio -i "/tmp/perf-$proc.data" --percent-limit 0.3 \
        > "$OUT/perf-$proc.txt" 2>&1
    perf stat -e cycles,instructions,branches,branch-misses,cache-references,\
cache-misses,L1-dcache-load-misses,LLC-load-misses,dTLB-load-misses \
        -p "$PID" -- sleep 10 > "$OUT/perfstat-$proc.txt" 2>&1
done
echo "profiling concluido" | tee -a "$OUT/profile.log"
