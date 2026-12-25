#!/bin/bash
set -euo pipefail
export PYTHONDONTWRITEBYTECODE=1
# Executa a qualificação direta do gerador (UAC->UAS sem SBC) com saída local
# no container e cópia final para /repo.
ARGS=("$@")
OUT_REPO=""
KEEP=0
FORCE=0
for ((i=0; i<${#ARGS[@]}; i++)); do
    case "${ARGS[$i]}" in
        --out) OUT_REPO="${ARGS[$((i+1))]:-}" ;;
        --keep-full-pcap) KEEP=1 ;;
    esac
done

if [[ -n "$OUT_REPO" && "$OUT_REPO" == /repo/benchmarks/capacity-cps10/* ]]; then
    if [[ -f "$OUT_REPO/result.json" ]]; then
        echo "resultado já existe: $OUT_REPO" >&2
        exit 1
    fi
    LOCAL_OUT="/tmp/luminor-direct/run-$$-$(date +%s%N)"
    mkdir -p "$LOCAL_OUT"
    MODIFIED=("${ARGS[@]}")
    for ((i=0; i<${#MODIFIED[@]}; i++)); do
        if [[ "${MODIFIED[$i]}" == "--out" ]]; then
            MODIFIED[$((i+1))]="$LOCAL_OUT"
        fi
    done
    set +e
    python3 /repo/benchmarks/capacity-cps10/generator/generator_direct.py "${MODIFIED[@]}"
    RC=$?
    set -e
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

exec python3 /repo/benchmarks/capacity-cps10/generator/generator_direct.py "$@"
