#!/bin/bash
# Executa uma lista de casos sequencialmente, sem abortar em FAIL/DEGRADED.
# Uso: bash run_cases.sh <wrapper_experimento.sh> <casos.tsv> <saida_raiz>
# Cada linha de casos.tsv: nome<TAB>argumentos completos (sem --out).
# Linhas vazias ou iniciadas por # sao ignoradas.
set -uo pipefail
WRAPPER="$1"
CASES="$2"
ROOT="$3"
mkdir -p "$ROOT"
RESULTS="$ROOT/runner-results.tsv"
printf 'name\trc\tduration_s\tfinished_utc\n' >> "$RESULTS"
while IFS=$'\t' read -r name extra || [[ -n "${name:-}" ]]; do
    [[ -z "${name:-}" || "$name" == \#* ]] && continue
    out="$ROOT/$name"
    if [[ -f "$out/result.json" ]]; then
        echo "== SKIP $name (resultado existente)"
        continue
    fi
    echo "== START $name $(date -u +%FT%TZ)"
    start=$(date +%s)
    # shellcheck disable=SC2086
    bash "$WRAPPER" $extra --out "$out"
    rc=$?
    duration=$(( $(date +%s) - start ))
    printf '%s\t%s\t%s\t%s\n' "$name" "$rc" "$duration" "$(date -u +%FT%TZ)" >> "$RESULTS"
    echo "== END $name rc=$rc duration=${duration}s"
done < "$CASES"
