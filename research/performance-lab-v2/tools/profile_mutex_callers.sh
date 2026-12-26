# Perfil do RTPengine com call graph para identificar o dono de __mutex_lock (kernel).
# Metodo "inside": o perf roda no proprio container do SBC (imagem derivada
# luminor-sbc-prof:local = candidate + linux-perf), sem container anexado — a
# topologia anexada (--pid=container:) morreu ~2 s apos iniciar o record
# (evidencia em results/profiling/mutex-callers/attempt1-attached/).
# Uso (container com caps NET_ADMIN, SYS_ADMIN e SYSLOG):
#   docker run -d --name sbcprof --network none -e OUT=/repo/benchmarks/capacity-cps10/results/perf-new \
#     --cap-add NET_ADMIN --cap-add SYS_ADMIN --cap-add SYSLOG \
#     -v <lab>:/repo -v luminor-ngfix-assets:/assets:ro \
#     --entrypoint /bin/bash luminor-sbc-prof:local \
#     /repo/research/performance-lab-v2/tools/profile_mutex_callers.sh \
#     /repo/benchmarks/capacity-cps10/scripts/local_experiment.sh <args da rodada...>
# Espera a rampa terminar (fds do rtpengine estaveis) com carga ativa
# (>= 100% de um nucleo), grava 60 s de perf record -g e gera os relatorios
# dos chamadores de __mutex_lock. Informe OUT com um diretório novo.
# PROFILE_MODE=stat mede contadores em rodada separada.
set -uo pipefail
OUT=${OUT:?informe um diretório de evidência novo}
PROFILE_MODE=${PROFILE_MODE:-record}
if [[ "$PROFILE_MODE" != record && "$PROFILE_MODE" != stat ]]; then
    echo "PROFILE_MODE inválido" >&2
    exit 2
fi
mkdir -- "$OUT" || exit 1
WORK=$(mktemp -d) || exit 1
trap 'rm -r -- "$WORK"' EXIT
LOG="$OUT/exec.log"
BENCH_LOG="$OUT/bench.log"
echo "inicio $(date -u +%FT%TZ)" > "$LOG"

# 1) executa a rodada em background
"$@" > "$BENCH_LOG" 2>&1 &
BENCH=$!

# 2) espera o rtpengine subir (ate 300 s)
PID=""
for _ in $(seq 1 150); do
    PID=$(pgrep -o rtpengine || true)
    [ -n "$PID" ] && break
    sleep 2
done
if [ -z "$PID" ]; then
    echo "rtpengine nao encontrado" >> "$LOG"
    wait "$BENCH"
    exit 1
fi
echo "rtpengine pid=$PID" >> "$LOG"
read -r executable_hash _ < <(sha256sum "/proc/$PID/exe")
printf '%s %s\n' "$PID" "$executable_hash" > "$OUT/process.stat"

# 3) espera a rampa terminar (contagem de fds estavel por 10 s) E carga ativa
#    (>= 500 ticks/5s = 100% de um nucleo); durante a rampa os fds crescem
#    ~200 a cada 5 s e param exatamente no inicio da janela de medição.
STABLE=0
ACTIVE=0
PREV_TICKS=$(awk '{print $14+$15}' "/proc/$PID/stat")
PREV_FD=$(ls "/proc/$PID/fd" 2>/dev/null | wc -l)
for _ in $(seq 1 36); do
    sleep 5
    if [ ! -d "/proc/$PID" ]; then
        echo "rtpengine saiu antes da carga" >> "$LOG"
        wait "$BENCH"
        exit 1
    fi
    CUR_TICKS=$(awk '{print $14+$15}' "/proc/$PID/stat")
    CUR_FD=$(ls "/proc/$PID/fd" 2>/dev/null | wc -l)
    DELTA=$((CUR_TICKS - PREV_TICKS))
    PREV_TICKS=$CUR_TICKS
    if [ "$DELTA" -ge 500 ]; then
        ACTIVE=1
    fi
    if [ "$CUR_FD" = "$PREV_FD" ] && [ "$CUR_FD" -gt 500 ]; then
        STABLE=$((STABLE + 1))
    else
        STABLE=0
    fi
    PREV_FD=$CUR_FD
    if [ "$ACTIVE" = 1 ] && [ "$STABLE" -ge 2 ]; then
        break
    fi
done
echo "carga_ativa=$ACTIVE fd_estavel=$STABLE fds=$PREV_FD record_inicio=$(date -u +%FT%TZ)" >> "$LOG"
if [[ "$ACTIVE" != 1 || "$STABLE" -lt 2 ]]; then
    echo "carga sustentada não reconhecida antes da coleta" >> "$LOG"
    wait "$BENCH"
    exit 1
fi

if [[ "$PROFILE_MODE" == stat ]]; then
    events=task-clock,context-switches,cpu-migrations
    if perf stat -e cycles,instructions,cache-misses -- true >> "$LOG" 2>&1; then
        events+=,cycles,instructions,cache-misses
    fi
    if perf stat -e syscalls:sys_enter_epoll_ctl -- true >> "$LOG" 2>&1; then
        events+=,syscalls:sys_enter_epoll_ctl
    fi
    start=$(date +%s.%N)
    timeout 75 perf stat -x, -o "$OUT/stat.csv" -p "$PID" -e "$events" -- sleep 60
    profile_rc=$?
    printf '%s %s %s\n' "$start" "$(date +%s.%N)" "$profile_rc" > "$OUT/collection.stat"
    echo "contadores=$events" >> "$LOG"
    wait "$BENCH"
    bench_rc=$?
    [[ "$profile_rc" == 0 && "$bench_rc" == 0 ]]
    exit $?
fi

# 4) A coleta usa uma janela por rodada. O método fp pode ser selecionado
#    numa rodada nova caso o unwind DWARF falhe.
start=$(date +%s.%N)
timeout 75 stdbuf -oL -eL perf record -F 999 -g --call-graph "${PROFILE_CALLGRAPH:-dwarf,4096}" \
    -o "$WORK/perf.data" -p "$PID" -- sleep 60 >> "$LOG" 2>&1
profile_rc=$?
printf '%s %s %s\n' "$start" "$(date +%s.%N)" "$profile_rc" > "$OUT/collection.stat"

# 5) relatorios dos chamadores de __mutex_lock
wait "$BENCH"
RC=$?
if [[ -s "$WORK/perf.data" ]]; then
    mv -- "$WORK/perf.data" "$OUT/perf.data" || exit 1
    perf report -i "$OUT/perf.data" --stdio --call-graph=caller \
        -S __mutex_lock > "$OUT/mutex-callers.txt" 2>&1 || profile_rc=1
    perf report -i "$OUT/perf.data" --stdio --call-graph=caller \
        --percent-limit 0.2 > "$OUT/full-report.txt" 2>&1 || profile_rc=1
else
    profile_rc=1
fi
echo "benchmark_rc=$RC concluido $(date -u +%FT%TZ)" >> "$LOG"
[[ "$profile_rc" == 0 && "$RC" == 0 ]]
