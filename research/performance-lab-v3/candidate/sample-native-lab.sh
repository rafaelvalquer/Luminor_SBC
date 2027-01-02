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

own_net=${LUMINOR_NATIVE_OBSERVED_NET:-$(readlink /proc/self/ns/net)}
[[ $own_net =~ ^net:\[[0-9]+\]$ ]]
pattern='qemu-system-x86|sipp|rtpengine|opensips'
vm_suite='(^|[[:space:]])([^[:space:]]*/)?(run|retry)-v[0-9]{3}-[^[:space:]/]+\.sh([[:space:]]|$)'
while :; do
    stamp=$(date -u +%Y-%m-%dT%H:%M:%S.%NZ)
    status=quiet
    competitors=()
    if pids=$(pgrep -x "$pattern"); then
        for pid in $pids; do
            if net=$(readlink "/proc/$pid/ns/net"); then
                if [[ $net != "$own_net" ]]; then competitors+=("$pid"); fi
            elif stat=$(cat "/proc/$pid/stat" 2>/dev/null); then
                state=${stat##*) }
                if [[ $state != Z\ * && $state != X\ * ]]; then status=unknown; fi
            fi
        done
        if ((${#competitors[@]})); then status=busy; fi
    elif [[ $? != 1 ]]; then
        status=unknown
    fi
    if [[ $status == quiet ]]; then
        # Entre boots não há QEMU, mas o mesmo runner ainda pode iniciar outra VM.
        if wrappers=$(pgrep -f "$vm_suite"); then
            mapfile -t competitors <<< "$wrappers"
            status=busy
        elif [[ $? != 1 ]] || ! external_quiet; then
            status=unknown
        fi
    fi
    printf '%s\t%s\t%s\n' "$stamp" "$status" "${competitors[*]}"
    if [[ $status == busy ]]; then
        for pid in "${competitors[@]}"; do
            if command_name=$(cat "/proc/$pid/comm" 2>/dev/null); then
                printf '%s\t%s\t%s\n' "$stamp" "$pid" "$command_name" >&2
            fi
        done
    fi
    [[ $status == quiet ]] || exit 2
    sleep 2
done
