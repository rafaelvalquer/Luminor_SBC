# Perfil do RTPengine com call graph para identificar o dono do __mutex_lock (kernel).
# Executar no Ryzen com o SBC real sob Bridge c1000 (mesma config do profiling anterior).
# Requer: container luminor-sbc-lab + perf com permissao (perf_event_paranoid adequado).
# Saida: perf.data + relatorio dos chamadores de mutex_lock.
set -uo pipefail
OUT=${OUT:-/repo/research/performance-lab-v2/results/profiling/mutex-callers}
mkdir -p "$OUT"

# 1) sobe o SBC e a carga (mesmo fluxo do benchmark local, sem captura pesada)
#    -> use o local_experiment.sh com --tag perf-mutex e capture a janela de carga
# 2) durante a janela estavel, coleta o perfil do processo rtpengine:
PID=$(pgrep -f 'bin/rtpengine' | head -1)
if [ -z "$PID" ]; then
    echo "rtpengine nao encontrado - rode o benchmark primeiro"
    exit 1
fi

perf record -F 999 -g --call-graph dwarf -p "$PID" -o "$OUT/perf.data" -- sleep 30
perf report -i "$OUT/perf.data" --stdio --call-graph=caller \
    -S __mutex_lock 2>/dev/null > "$OUT/mutex-callers.txt" || \
perf report -i "$OUT/perf.data" --stdio --call-graph=caller > "$OUT/full-report.txt"

echo "== chamadores de mutex_lock =="
grep -A6 -m5 'mutex_lock' "$OUT/mutex-callers.txt" 2>/dev/null || tail -40 "$OUT/full-report.txt"
