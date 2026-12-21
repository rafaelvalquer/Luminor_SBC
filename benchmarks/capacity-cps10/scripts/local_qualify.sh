#!/bin/bash
# Qualificação funcional local (Ryzen/Docker): 5 modos, carga curta, CAPS 10.
# Executar dentro da imagem luminor-sbc-lab com /repo, /assets e /rc2 montados.
set -euo pipefail
ROOT=/repo/benchmarks/capacity-cps10
OUT="${1:-$ROOT/results/qualification}"
SBC_CPUS="${SBC_CPUS:-16,18,20,22}"
GEN_CPUS="${GEN_CPUS:-24,26,28,30}"
UAC_CPUS="${UAC_CPUS:-24}"
UAS_CPUS="${UAS_CPUS:-26}"
SCRIPT=/repo/benchmarks/capacity-cps10/scripts/local_experiment.sh

run_case() {
    local name="$1" mode="$2" calls="$3" window="$4" extra="${5:-}"
    echo "== qualificação $name (modo=$mode chamadas=$calls janela=${window}s)"
    rm -rf "$OUT/$name"
    "$SCRIPT" --machine ryzen --mode "$mode" --calls "$calls" --caps 10 \
        --window "$window" --settle 3 \
        --sbc-cpus "$SBC_CPUS" --gen-cpus "$GEN_CPUS" \
        --uac-cpus "$UAC_CPUS" --uas-cpus "$UAS_CPUS" \
        --out "$OUT/$name" --capture sip --keep-full-pcap --qualification \
        --tag "qualification-$name" $extra
}

run_case local_bridge_q1 bridge 10 15
run_case local_passthrough_g711_q1 passthrough_g711 5 12
run_case local_passthrough_g729_q1 passthrough_g729 5 12
run_case local_standard_q1 standard 5 12 "--rc2-lib /rc2/reference/lib/libbcg729.so.0"
run_case local_luminor_q1 luminor 5 12 "--rc2-lib /rc2/optimized/lib/libbcg729.so.0"
