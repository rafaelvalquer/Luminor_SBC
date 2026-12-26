#!/usr/bin/env bash
# Executa dois patamares na mesma reserva do Ryzen, sem instrumentação das engines.
set -euo pipefail
umask 077

usage() {
    printf 'Uso: %s RUNTIME SAIDA_NOVA [--frontier] [--reverse] [--preflight-only]\n' "$0" >&2
    exit 2
}
[[ $# -ge 2 ]] || usage

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
runtime=$(realpath -e -- "$1")
out=$2
shift 2
lower=1000
upper=1125
reverse=0
preflight_only=0
for option; do
    case $option in
        --frontier) lower=1125; upper=1250 ;;
        --reverse) reverse=1 ;;
        --preflight-only) preflight_only=1 ;;
        *) usage ;;
    esac
done
profiles=("c$lower" "c$upper")
if [[ $reverse == 1 ]]; then profiles=("c$upper" "c$lower"); fi
mkdir -- "$out"
out=$(realpath -e -- "$out")
monitor=
stop_monitor() {
    if [[ $monitor ]]; then
        kill "$monitor" 2>/dev/null || true
        wait "$monitor" 2>/dev/null || true
        monitor=
    fi
}
trap stop_monitor EXIT

status() { printf '%s\n' "$1" > "$out/status"; }
contention_observed() { awk 'NF > 1 { found=1 } END { exit !found }' "$out/occupancy.log"; }
scan() {
    ps --cols 160 -eo pid=,stat=,comm= | awk -v include_sbc="$1" '
        $2 !~ /^Z/ && ($3 ~ /^(qemu-system-|apt-get$|dpkg$)/ ||
                     (include_sbc && $3 ~ /^(sipp|opensips|rtpengine)$/)) {print $1 ":" $3}
    '
}

df -PB1 -- /mnt/c /dev/shm "$out" > "$out/space.txt"
printf 'lower=%s\nupper=%s\nfirst=%s\nsecond=%s\n' \
    "$lower" "$upper" "${profiles[@]}" > "$out/plan.txt"
if [[ $(awk 'NR == 2 { print $4 }' "$out/space.txt") == 0 ]]; then
    status VOLUME_SISTEMA_CHEIO
    exit 3
fi
exec 9>>/dev/shm/luminor-epoll-abba.lock
if ! flock -n 9; then
    status BANCADA_OCUPADA
    exit 3
fi
scan 1 > "$out/preflight.log"
if [[ -s $out/preflight.log ]]; then
    status BANCADA_OCUPADA
    exit 3
fi

runner=$here/run_local_bridge_diagnostic.sh
auditor=$here/bridge_bracket.py
(cd -- "$runtime" && sha256sum -c --strict --quiet SHA256SUMS)
sha256sum -- "$runtime/SHA256SUMS" "$0" "$runner" "$auditor" "$here/../../../benchmarks/capacity-cps10/generator/experiment.py" \
    > "$out/inputs.sha256"
if [[ $preflight_only == 1 ]]; then
    status PRE_TESTE_APROVADO
    exit 0
fi

unset LD_PRELOAD LUMINOR_RTPENGINE_EXTRA_ARGS LUMINOR_RTPENGINE_IO_URING_BUFFERS
unset LUMINOR_BRIDGE_TRACEFS LUMINOR_BRIDGE_TID_HELPER LUMINOR_BRIDGE_TRACE_INSTANCE
(
    exec 9>&-
    taskset -pc 4 "$BASHPID" >/dev/null
    while :; do
        seen=$(scan 0 | paste -sd, -)
        printf '%s %s\n' "$(date +%s.%N)" "$seen"
        sleep 1
    done
) > "$out/occupancy.log" &
monitor=$!
status EM_EXECUCAO

for profile in "${profiles[@]}"; do
    scan 1 > "$out/$profile.preflight.log"
    if [[ -s $out/$profile.preflight.log ]] || ! kill -0 "$monitor" || contention_observed; then
        status BANCADA_OCUPADA_OU_MONITOR_INDISPONIVEL
        exit 3
    fi
    rc=0
    LUMINOR_BRIDGE_PAIR_RESOURCES=$upper bash "$runner" "$runtime" "$out/$profile" bridge-no-stdin "$profile" \
        > "$out/$profile.log" 2>&1 || rc=$?
    printf '%s\n' "$rc" > "$out/$profile.exit-code"
    if [[ $rc != 0 ]]; then
        status RODADA_INTERROMPIDA
        exit "$rc"
    fi
done

scan 0 > "$out/postflight.log"
if ! kill -0 "$monitor"; then
    status MONITOR_INDISPONIVEL
    exit 3
fi
stop_monitor

rc=0
python3 -B "$auditor" "$out/c$lower/bridge" "$lower" "$upper" --audit-existing \
    --compare-with "$out/c$upper/bridge" > "$out/pair.json" || rc=$?
if [[ -s $out/postflight.log || ! -s $out/occupancy.log ]] || contention_observed; then
    status BANCADA_COMPARTILHADA_OU_SEM_AMOSTRAS
    exit 3
fi
if [[ $rc != 0 ]]; then
    status REVISAR
    exit "$rc"
fi
status PAR_EXPLORATORIO
