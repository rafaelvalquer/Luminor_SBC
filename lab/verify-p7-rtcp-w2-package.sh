#!/usr/bin/env bash
# Exercise the installed P2 + W2 executable in a disposable network namespace.
set -euo pipefail
export LC_ALL=C
[[ ( $# == 1 || ( $# == 2 && $2 == --deferred-receipts ) ) &&
    $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
binary=$(realpath -e -- "$1")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
stage=$(mktemp -d)
pid=
stop() {
    if [[ $pid ]]; then
        kill -TERM "$pid" && wait "$pid" || { cat "$stage/$mode.log" >&2; return 1; }
        pid=
    fi
}
trap 'stop || true; rm -rf -- "$stage"' EXIT
ip link set lo up
for address in 192.168.56.20 192.168.56.30 192.168.56.40; do ip addr add "$address/32" dev lo; done
for mode in legacy windows; do
    options=()
    if [[ $mode == windows ]]; then
        options+=(--homer-unix="$stage/hep.sock" --homer-id=271 --homer-enable-rtcp-monologues)
    fi
    "$binary" --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
        --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 \
        --codec-direction-limits=2,2,1,1 "${options[@]}" >"$stage/$mode.log" 2>&1 &
    pid=$!
    python3 -B "$repo/lab/rtpengine_ng.py" --wait 5 ping || { cat "$stage/$mode.log"; exit 1; }
    if [[ $mode == legacy ]]; then
        python3 -B "$repo/lab/check-p2-deferred-direction.py"
    elif [[ ${2:-} == --deferred-receipts ]]; then
        python3 -B "$repo/lab/check-p2-deferred-direction.py" --rtcp-w2
    else
        PYTHONPATH="$repo/lab" python3 -B "$repo/lab/check-p7-rtcp-w2-package.py"
    fi
    stop
done
