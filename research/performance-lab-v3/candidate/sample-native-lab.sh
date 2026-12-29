#!/usr/bin/env bash
# Observa processos concorrentes no namespace de PID da distribuição WSL.
set -euo pipefail

external=${LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS:-}
external_quiet() {
    local line epoch now
    [[ -z $external ]] && return 0
    line=$(tail -n 1 -- "$external") && [[ $line == *$'\tquiet\t\twindows+other-wsl' ]] &&
        epoch=$(date -u -d "${line%%$'\t'*}" +%s) && now=$(date -u +%s) &&
        ((now - epoch >= 0 && now - epoch <= 15))
}
if [[ ${1:-} == --check-external ]]; then
    external_quiet
    exit
fi

# Um PID pode seguir no procfs depois que exit_task_namespaces remove seu netns.
# Só descarte um PID comprovadamente encerrado; uma tarefa viva ilegível invalida a amostra.
process_net() {
    local pid=$1 net stat state attempt
    for attempt in 1 2 3; do
        if net=$(readlink "/proc/$pid/ns/net" 2>/dev/null); then
            printf '%s\n' "$net"
            return 0
        fi
        if stat=$(cat "/proc/$pid/stat" 2>/dev/null); then
            state=${stat##*) }
            if [[ $state == Z\ * || $state == X\ * ]]; then return 1; fi
        elif [[ ! -d /proc/$pid ]]; then
            return 1
        fi
        if ((attempt < 3)); then sleep 0.02; fi
    done
    return 2
}

own_net=$(readlink /proc/self/ns/net)
pattern='qemu-system-x86|sipp|rtpengine|opensips'
vm_suite='(^|[[:space:]])([^[:space:]]*/)?(run|retry)-v[0-9]{3}-[^[:space:]/]+\.sh([[:space:]]|$)'
while :; do
    stamp=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
    status=quiet
    competitors=()
    if pids=$(pgrep -x "$pattern"); then
        for pid in $pids; do
            if net=$(process_net "$pid"); then
                if [[ $net != "$own_net" ]]; then competitors+=("$pid"); fi
            elif [[ $? != 1 ]]; then
                status=unknown
                printf '%s namespace_unreadable pid=%s\n' "$stamp" "$pid" >&2
            fi
        done
        if ((${#competitors[@]})); then status=busy; fi
    elif [[ $? != 1 ]]; then
        status=unknown
        printf '%s process_query_failed\n' "$stamp" >&2
    fi
    if [[ $status == quiet ]]; then
        # Entre boots não há QEMU, mas o mesmo runner ainda pode iniciar outra VM.
        if wrappers=$(pgrep -f "$vm_suite"); then
            mapfile -t competitors <<< "$wrappers"
            status=busy
        elif [[ $? != 1 ]]; then
            status=unknown
            printf '%s suite_query_failed\n' "$stamp" >&2
        elif ! external_quiet; then
            status=unknown
            printf '%s external_observation_invalid\n' "$stamp" >&2
        fi
    fi
    printf '%s\t%s\t%s\n' "$stamp" "$status" "${competitors[*]}"
    [[ $status == quiet ]] || exit 2
    sleep 2
done
