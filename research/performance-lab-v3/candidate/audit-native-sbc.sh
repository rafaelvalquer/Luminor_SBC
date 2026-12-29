#!/usr/bin/env bash
# Replay an already closed native SBC run.
set -euo pipefail
umask 077

serial_reuse=0
if [[ ${1:-} == --serial-reuse ]]; then
    serial_reuse=1
    shift
fi
if [[ $# != 4 || $EUID != 0 || ! $2 =~ ^[0-9]+$ || ! $3 =~ ^[0-9]+$ ]]; then
    printf 'Uso como root: %s [--serial-reuse] RODADA_CONCLUIDA CPU_RTP CPU_MONOTONICA DIRETORIO_DOS_AUDITORES\n' "$0" >&2
    exit 2
fi
run=$(realpath -e -- "$1")
wire_cpu=$2
clock_cpu=$3
here=$(realpath -e -- "$4")
for auditor in audit-docker-bridge.sh audit_clock_lifecycle.py audit_docker_pair.py; do
    [[ -f $here/$auditor ]]
done
[[ $run =~ ^/var/tmp/luminor-native-perf\.[A-Za-z0-9_-]+/[A-Za-z0-9_-]+$ ]]
[[ -s $run/bridge/result.json && -s $run/bridge/manifest.sha256 && -s $run/wire/manifest.sha256 ]]
siblings=$(cat "/sys/devices/system/cpu/cpu$wire_cpu/topology/thread_siblings_list")
clock_siblings=$(cat "/sys/devices/system/cpu/cpu$clock_cpu/topology/thread_siblings_list")
if ((!serial_reuse)) && [[ $siblings == "$clock_siblings" ]]; then
    echo 'Use CPUs de núcleos físicos distintos para os dois replays.' >&2
    exit 2
fi

work=
audit=
wire_pid=
clock_pid=
comparison_pid=
committed=0
cancelled=0

cleanup() {
    if ((committed)) || [[ -z $work ]]; then return; fi
    if [[ $work/clock-audit.json -ef $run/clock-audit.json ]]; then
        rm -- "$run/clock-audit.json"
    fi
    if [[ -n $audit && $work/comparison-arm.json -ef $audit/comparison-arm.json ]]; then
        rm -- "$audit/comparison-arm.json"
    fi
}

stop() {
    local pid pgid
    trap '' INT TERM
    for pid in "$wire_pid" "$clock_pid" "$comparison_pid"; do
        [[ -n $pid ]] || continue
        pgid=$(ps -o pgid= -p "$pid" || true)
        if [[ ${pgid//[[:space:]]/} == "$pid" ]]; then
            kill -TERM -- "-$pid" 2>/dev/null || true
        else
            kill -TERM "$pid" 2>/dev/null || true
        fi
    done
    for pid in "$wire_pid" "$clock_pid" "$comparison_pid"; do
        if [[ -n $pid ]]; then wait "$pid" 2>/dev/null || true; fi
    done
    exit 130
}
trap cleanup EXIT
trap stop INT TERM

exec 9<>/dev/shm/luminor-native-profile-f.lock
printf 'Auditoria na fila exclusiva do Ryzen: %s\n' "$run"
deadline=$((SECONDS+1200))
while ! flock -n 9; do
    if ((SECONDS >= deadline)); then
        echo 'A bancada permaneceu ocupada durante a espera.' >&2
        exit 2
    fi
    sleep 1
done
for process in qemu-system-x86 sipp opensips rtpengine; do
    if pgrep -x "$process" >/dev/null; then
        printf 'Bancada ocupada por %s\n' "$process" >&2
        exit 2
    fi
done
[[ ! -e $run/clock-audit.json && ! -L $run/clock-audit.json ]]
work=$(mktemp -d -- "$run/replay.XXXXXXXX")
sha256sum -- "$0" "$here/audit-docker-bridge.sh" "$here/audit_clock_lifecycle.py" "$here/audit_docker_pair.py" \
    > "$work/auditor-sources.sha256"

printf 'Replays iniciados nas CPUs %s e %s: %s\n' "$wire_cpu" "$clock_cpu" "$work"
trap 'cancelled=1' INT TERM
setsid taskset -c "$wire_cpu" bash "$here/audit-docker-bridge.sh" "$run" \
    > "$work/conventional.log" 2> "$work/conventional.stderr" &
wire_pid=$!
wire_status=0
reuse=()
if ((serial_reuse)); then
    trap stop INT TERM
    if ((cancelled)); then stop; fi
    wait "$wire_pid" || wire_status=$?
    wire_pid=
    if ((wire_status)); then
        printf 'conventional_status=%s clock_status=not_run\n' "$wire_status" | tee "$work/status.txt"
        exit 1
    fi
    audit=$(head -n 1 "$work/conventional.log")
    [[ $audit == "$run"/audit.* && -f $audit/gates.tsv && -s $audit/wire.out ]]
    reuse=(--reuse-wire-report "$audit/wire.out")
    trap 'cancelled=1' INT TERM
fi
setsid taskset -c "$clock_cpu" python3 -B "$here/audit_clock_lifecycle.py" "$run" \
    --media --bind-original --validate-payload --verify-cdr "${reuse[@]}" \
    > "$work/clock-audit.json" 2> "$work/clock-audit.stderr" &
clock_pid=$!
trap stop INT TERM
if ((cancelled)); then stop; fi

if [[ -n $wire_pid ]]; then
    wait "$wire_pid" || wire_status=$?
    wire_pid=
fi
clock_status=0
wait "$clock_pid" || clock_status=$?
clock_pid=
printf 'conventional_status=%s clock_status=%s\n' "$wire_status" "$clock_status" | tee "$work/status.txt"
if ((wire_status || clock_status)); then exit 1; fi

audit=$(head -n 1 "$work/conventional.log")
[[ $audit == "$run"/audit.* && -f $audit/gates.tsv ]]
ln -- "$work/clock-audit.json" "$run/clock-audit.json"
trap 'cancelled=1' INT TERM
setsid taskset -c "$wire_cpu" python3 -B "$here/audit_docker_pair.py" --require-clock --require-host-coverage "$audit" \
    > "$work/comparison-arm.json" 2> "$work/comparison-arm.stderr" &
comparison_pid=$!
trap stop INT TERM
if ((cancelled)); then stop; fi
if ! wait "$comparison_pid"; then
    comparison_pid=
    printf 'Comparação reprovada. Consulte %s/comparison-arm.stderr.\n' "$work" >&2
    exit 1
fi
comparison_pid=
ln -- "$work/comparison-arm.json" "$audit/comparison-arm.json"
printf 'audit=%s\n' "$audit"
sha256sum -- "$run/bridge/result.json" "$audit/wire.out" "$run/clock-audit.json" \
    "$run/native-host-observations.tsv" "$run/native-external-host-observations.tsv" "$audit/comparison-arm.json"
committed=1
