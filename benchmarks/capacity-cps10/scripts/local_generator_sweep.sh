#!/bin/bash
# Executa varredura de patamares na qualificação direta do gerador local.
# Uso: local_generator_sweep.sh <modo> "c1 c2 c3" [window] [prefix]
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
MODE="${1:?modo}"
LEVELS="${2:?lista de chamadas}"
WINDOW="${3:-30}"
PREFIX="${4:-bridge}"
for c in $LEVELS; do
    out="/repo/benchmarks/capacity-cps10/results/qualification/generator_direct/${PREFIX}_c${c}_w${WINDOW}_explore1"
    if [[ -f "$out/result.json" ]]; then
        echo "skip c=$c"
        continue
    fi
    echo "start ${MODE} c=${c} $(date -u +%FT%TZ)"
    log="/tmp/direct_${MODE}_c${c}.log"
    rc=0
    /repo/benchmarks/capacity-cps10/scripts/local_generator_direct.sh \
        --mode "$MODE" --calls "$c" --caps 10 --window "$WINDOW" --settle 3 \
        --gen-cpus 24,26,28,30 --uac-cpus 24 --uas-cpus 26 --tcpdump-cpu 31 \
        --capture sip --rtp-sample-seconds 1 --out "$out" \
        --tag "explore-generator-direct-${MODE}-c${c}-w${WINDOW}" > "$log" 2>&1 || rc=$?
    echo "end ${MODE} c=${c} rc=${rc} $(date -u +%FT%TZ)"
    if [[ -d "$out" ]]; then
        cp "$log" "$out/runner.log" 2>/dev/null || true
    fi
done
