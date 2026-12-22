#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
# Executa uma rodada local (Ryzen/Docker) em container sem rota padrão.
# Uso: docker run ... /repo/benchmarks/capacity-cps10/scripts/local_experiment.sh --machine ryzen ...
# Quando --out aponta para /repo, a rodada escreve em /tmp (disco local do
# container) e só copia os artefatos para o bind mount ao final, evitando
# contaminação de CPU/I/O do host Windows durante a medição.
ip link set lo up
for a in 192.168.56.10 192.168.56.20 192.168.56.30; do
    ip addr add "$a/32" dev lo 2>/dev/null || true
done

ARGS=("$@")
OUT_REPO=""
KEEP=0
FORCE=0
for ((i=0; i<${#ARGS[@]}; i++)); do
    case "${ARGS[$i]}" in
        --out) OUT_REPO="${ARGS[$((i+1))]:-}" ;;
        --keep-full-pcap) KEEP=1 ;;
        --force) FORCE=1 ;;
    esac
done

run_python() {
    python3 /repo/benchmarks/capacity-cps10/generator/experiment.py \
        --runtime /assets \
        --compile-trunks /repo/engines/opensips/compile-trunks.py \
        --sipp "${SIPP_BIN:-/usr/bin/sipp}" \
        "$@"
}

if [[ -n "$OUT_REPO" && "$OUT_REPO" == /repo/benchmarks/capacity-cps10/* ]]; then
    if [[ -f "$OUT_REPO/result.json" && "$FORCE" != "1" ]]; then
        echo "resultado já existe (use --force para reexecutar): $OUT_REPO" >&2
        exit 1
    fi
    LOCAL_OUT="/tmp/luminor-runs/run-$$-$(date +%s%N)"
    mkdir -p "$LOCAL_OUT"
    MODIFIED=("${ARGS[@]}")
    for ((i=0; i<${#MODIFIED[@]}; i++)); do
        if [[ "${MODIFIED[$i]}" == "--out" ]]; then
            MODIFIED[$((i+1))]="$LOCAL_OUT"
        fi
    done
    set +e
    run_python "${MODIFIED[@]}"
    RC=$?
    set -e
    if [[ "$FORCE" == "1" && -e "$OUT_REPO" ]]; then
        rm -rf -- "$OUT_REPO"
    fi
    mkdir -p "$OUT_REPO"
    shopt -s dotglob nullglob
    for f in "$LOCAL_OUT"/*; do
        name="$(basename "$f")"
        if [[ "$KEEP" != "1" && ( "$name" == "capture.pcap" || "$name" == "rtp_sample.pcap" ) ]]; then
            continue
        fi
        cp -a -- "$f" "$OUT_REPO"/
    done
    rm -rf -- "$LOCAL_OUT"
    exit "$RC"
fi

exec python3 /repo/benchmarks/capacity-cps10/generator/experiment.py \
    --runtime /assets \
    --compile-trunks /repo/engines/opensips/compile-trunks.py \
    --sipp "${SIPP_BIN:-/usr/bin/sipp}" \
    "$@"
