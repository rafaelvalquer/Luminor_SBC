#!/bin/bash
# Captura hotspots por funcao com perf top --stdio em container de benchmark ativo.
# Requer: --pid=container:<nome> e --cap-add SYS_ADMIN.
set -uo pipefail
OUT="${1:-/repo/research/performance-lab-v2/results/profiling}"
mkdir -p "$OUT"

PID=$(pgrep -o rtpengine || true)
if [ -n "${PID:-}" ]; then
    echo "rtpengine pid=$PID"
    timeout -s INT 15 perf top --stdio -p "$PID" -g > "$OUT/pertop-rtpengine.txt" 2>&1 || true
else
    echo "rtpengine nao encontrado" | tee "$OUT/pertop-rtpengine.txt"
fi

PID2=$(pgrep -o opensips || true)
if [ -n "${PID2:-}" ]; then
    echo "opensips pid=$PID2"
    timeout -s INT 10 perf top --stdio -p "$PID2" > "$OUT/pertop-opensips.txt" 2>&1 || true
fi
echo done
