#!/bin/bash
# Executa uma rodada de benchmark e perfilа rtpengine/opensips de dentro do
# container do SBC (onde todos os DSOs estao presentes e os simbolos resolvem).
# Uso: bash run_with_perf.sh <comando_completo_da_rodada...>
set -uo pipefail
OUT=${OUT:-/repo/research/performance-lab-v2/results/profiling/inside}
mkdir -p "$OUT"

"$@" &
BENCH=$!

sleep 45  # aquecimento/rampa

for proc in rtpengine opensips; do
    PID=$(pgrep -o "$proc" || true)
    if [ -z "${PID:-}" ]; then
        echo "$proc nao encontrado" >> "$OUT/inside.log"
        continue
    fi
    echo "$proc pid=$PID" >> "$OUT/inside.log"
    perf record -F 999 -g --call-graph fp -o "/tmp/perf-$proc.data" \
        -p "$PID" -- sleep 15 > "$OUT/record-$proc.log" 2>&1 || true
    perf report --stdio -i "/tmp/perf-$proc.data" --percent-limit 0.3 \
        > "$OUT/perf-$proc-inside.txt" 2>&1 || true
done

wait "$BENCH"
echo "rodada e profiling concluidos" >> "$OUT/inside.log"
