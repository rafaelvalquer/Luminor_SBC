#!/usr/bin/env bash
set -euo pipefail
umask 077

[[ $$ == 1 && $1 != "$(readlink /proc/self/ns/net)" ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
for family in -4 -6; do
    [[ -z $(ip "$family" route show table all default) ]]
done
ip link set lo up
cpu=$2
shift 2
exec taskset -c "$cpu" python3 -B "$@" --tcpdump-user "$(id -un)"
