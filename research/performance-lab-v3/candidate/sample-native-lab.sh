#!/usr/bin/env bash
# Observa processos concorrentes no namespace de PID da distribuição WSL.
set -euo pipefail

own_net=$(readlink /proc/self/ns/net)
pattern='qemu-system-x86|sipp|rtpengine|opensips'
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
    printf '%s\t%s\t%s\n' "$stamp" "$status" "${competitors[*]}"
    [[ $status == quiet ]] || exit 2
    sleep 2
done
