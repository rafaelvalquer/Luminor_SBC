#!/bin/bash
# Pares A/B FP-A2b (revalidacao) vs controle, no ambiente Hostinger.
# Alterna controle/A2b a cada rodada para reduzir deriva. Nao toca no runtime original
# alem do bin/rtpengine, que e restaurado ao final.
set -uo pipefail
RT=/tmp/luminor-25375d0-runtime
SRC=/tmp/luminor-cps10-src
OUT=${OUT:-/tmp/fp-a2-runs}
PAIRS=${PAIRS:-4}
FIRST=${FIRST:-1}
CALLS=${CALLS:-1000}
mkdir -p "$OUT"

[ -f "$RT/bin/rtpengine.orig" ] || cp "$RT/bin/rtpengine" "$RT/bin/rtpengine.orig"

run_one() { # $1 = binario, $2 = tag
    cp "$1" "$RT/bin/rtpengine" || { echo "ERRO: swap falhou para $2"; return 1; }
    want=$(sha256sum "$1" | cut -d' ' -f1)
    got=$(sha256sum "$RT/bin/rtpengine" | cut -d' ' -f1)
    if [ "$want" != "$got" ]; then
        echo "ERRO: hash do binario nao confere em $2 ($want != $got)"
        return 1
    fi
    echo "== inicio $2 bin=${want:0:16} $(date -u) =="
    bash "$SRC/benchmarks/capacity-cps10/scripts/hostinger_experiment.sh" \
        --machine hostinger --mode bridge --calls "$CALLS" --caps 10 --window 60 --settle 5 \
        --sbc-cpus 0,1 --gen-cpus 2,3 --uac-cpus 2 --uas-cpus 3 \
        --out "$OUT/$2" --tag "$2" --force 2>&1 | tail -5
    echo "== fim $2 rc=$? $(date -u) =="
}

fails=0
for i in $(seq "$FIRST" $((FIRST + PAIRS - 1))); do
    # ABBA: pares impares comecam no controle, pares pares no A2b (controla deriva)
    if [ $((i % 2)) -eq 1 ]; then
        run_one /tmp/fp-a2-build/rtpengine-control "ctrl-p$i" || fails=$((fails+1))
        run_one /tmp/fp-a2-build/rtpengine-a2b     "a2b-p$i"  || fails=$((fails+1))
    else
        run_one /tmp/fp-a2-build/rtpengine-a2b     "a2b-p$i"  || fails=$((fails+1))
        run_one /tmp/fp-a2-build/rtpengine-control "ctrl-p$i" || fails=$((fails+1))
    fi
done

cp "$RT/bin/rtpengine.orig" "$RT/bin/rtpengine"
echo "PAIRS-DONE falhas=$fails"
