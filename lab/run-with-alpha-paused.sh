#!/usr/bin/env bash
# Run inside the Lightsail suite lock. The command must not acquire it again.
set -euo pipefail
[[ $# -gt 0 ]]
target=luminor-sbc-alpha.target
units=(luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service)

if systemctl is-active --quiet "$target"; then
    resume() {
        local status=$?
        if ! sudo -n systemctl start "$target"; then
            echo 'A retomada do console Alpha falhou.' >&2
            exit 1
        fi
        exit "$status"
    }
    trap resume EXIT
    sudo -n systemctl stop "$target" "${units[@]}"
    for unit in "${units[@]}"; do
        [[ $(systemctl show --property=ActiveState --value "$unit") == inactive ]]
    done
fi

"$@"
