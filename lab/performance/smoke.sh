#!/usr/bin/env bash
# Prova funcional PCMA no runtime instalado. Execute no host Linux reservado.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin
self=$(realpath -e -- "$0")
repo=$(cd -- "$(dirname -- "$self")/../.." && pwd -P)

if [[ ${1:-} != --worker ]]; then
    [[ $# == 4 ]] || { echo "uso: bash smoke.sh <máquina> <raiz privada> <módulos OpenSIPS> <lock>" >&2; exit 2; }
    machine=$1
    base=$(realpath -e -- "$2")
    modules=$(realpath -e -- "$3")
    lock=$(realpath -m -- "$4")
    [[ $machine == ryzen || $machine == hostinger || $machine == lightsail ]]
    [[ -d $base && -d $modules && -O $base && $(stat -c %a "$base") == 700 ]]
    [[ $machine != lightsail || $lock == "$HOME/luminor-lab/aws-suite.lock" ]]
    [[ -f $modules/b2b_logic.so ]]
    [[ -x /usr/sbin/opensips && -x /usr/bin/sipp && -x /usr/bin/rtpengine ]]
    for tool in ffmpeg tshark tcpdump ip ss systemd-run python3; do command -v "$tool" >/dev/null; done
    [[ $(df --output=avail -k -- "$base" | tail -1) -ge 524288 ]]
    privilege=()
    if (( EUID != 0 )); then privilege=(sudo -n); fi
    # O serviço possui a trava e o prazo mesmo sem SSH. Pré-crie o lock com o usuário da fila.
    : >>"$lock"
    out=$(mktemp -d "$base/smoke.XXXXXXXX")
    unit="luminor-perf-smoke-${out##*.}"
    printf 'evidências=%s unidade=%s\n' "$out" "$unit"
    exec "${privilege[@]}" systemd-run --unit="$unit" --wait --pipe --collect \
        -p RuntimeMaxSec=90s -p TimeoutStopSec=12s -p KillMode=control-group -p TasksMax=96 \
        -p MemoryMax=220M -p LimitFSIZE=32M -p UMask=0077 \
        /usr/bin/flock -n -E 75 "$lock" /bin/bash "$self" --worker "$machine" "$out" "$modules"
fi
[[ $# == 4 && -n ${INVOCATION_ID:-} ]]
machine=$2
out=$3
modules=$4

snapshot() {
    ip -br address | sort
    for family in -4 -6; do
        ip -j "$family" route show default | python3 -c '
import json, sys
routes = json.load(sys.stdin)
for route in routes:
    route.pop("expires", None)
print(json.dumps(routes, sort_keys=True))
'
    done
    ss -H -lntu | awk '{print $1, $5}' | sort
    if [[ $machine == lightsail ]]; then systemctl is-active luminor-sbc-alpha.target; fi
}

finish() {
    local code=$?
    trap - EXIT INT TERM HUP
    snapshot >"$out/host.after" || code=1
    cmp -s "$out/host.before" "$out/host.after" || code=1
    if [[ $code == 0 ]]; then
        mv -T -- "$out/smoke.json.tmp" "$out/smoke.json" || code=1
    fi
    printf '%s\n' "$code" >"$out/exit-status"
    exit "$code"
}
snapshot >"$out/host.before"
trap finish EXIT
trap 'exit 124' INT TERM HUP
export LUMINOR_LAB_COLLECT_BASELINE=0 LUMINOR_MEDIA_MODE=USERSPACE LUMINOR_LAB_MODULE_DIR="$modules"
bash "$repo/lab/run-p0-isolated.sh" pcma "$out/pilot" >"$out/service.log" 2>&1
python3 -B "$repo/lab/performance/smoke_report.py" "$out/pilot" \
    --machine "$machine" --modules "$modules" >"$out/smoke.json.tmp"
