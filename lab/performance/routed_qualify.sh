#!/bin/bash
set -euo pipefail
umask 077

job=$1 host=$2 scope=$3 sbc_vcpus=$4 calls=$5 caps=$6 window=$7
shift 7
[[ $sbc_vcpus == 1 || $sbc_vcpus == 2 ]]
[[ $scope == direct || ( $scope == local-bridge && -f runtime.index &&
    ( $host == hostinger || ( $host == lightsail && $sbc_vcpus == 1 ) ) ) ]]
[[ $job =~ ^[a-f0-9]{12}$ && $host =~ ^(hostinger|lightsail)$ ]]
if [[ $host == hostinger ]]; then
    export PATH="/var/tmp/luminor-p7-sipp377.RvuCFBmY/path:$PATH"
fi
root=$PWD
local_rc2=
if [[ -f rc2/profile.json ]]; then
    [[ $scope == local-bridge && $host == hostinger && $# == 4 ]]
    local_rc2=yes
    set -- "$@" rc2-local
fi
limits=$(python3 -B lab/performance/hold_plan.py node "$calls" "$caps" "$window" "$@")
read -r lifetime idle_min disk_min media_s ram_min sbc_port_max watch <<< "$limits"
sbc_lifetime=1800
if [[ $local_rc2 && $window == 1800 ]]; then sbc_lifetime=$lifetime; fi
disk=$(df -Pk . | awk 'NR==2 {print $4}')
ram=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
if (( disk < disk_min || ram < ram_min )); then
    printf 'FAIL_RESOURCE_LIMIT gerador com disco ou RAM abaixo da reserva\n' >&2
    exit 1
fi
python3 -B lab/performance/routed_resource.py "luminor-perf-generator-$job.service" "$3" > memory-limit.bytes
watcher=
cleanup() {
    if [[ $watcher ]]; then
        kill -TERM "$watcher" 2>/dev/null || true
        wait "$watcher" 2>/dev/null || true
    fi
}
trap cleanup EXIT
trap 'exit 124' TERM INT HUP
exec 3<&0
python3 -B lab/performance/routed_watch.py "luminor-perf-generator-$job.service" 3 </dev/null \
    > controller-watcher.log 2>&1 &
watcher=$!
exec 3<&-
for ((attempt=0; attempt<20; attempt++)); do
    kill -0 "$watcher"
    if [[ -f controller-watcher.ready ]]; then break; fi
    sleep .05
done
[[ -f controller-watcher.ready ]]
snapshot() {
    ip -br address | sort
    ip -4 route show default
    ip -6 route show default | sed -E 's/ expires [0-9]+sec//g'
    ss -H -lntu | awk '{ print $1, $5, $6 }' | sort
}
snapshot > host.before
sha256sum "$(command -v sipp)" > sipp.sha256
sipp -v > sipp-version.log 2>&1 || true
grep -iq 'SIPp' sipp-version.log
rc=0
unshare --net /bin/bash -c '
    set -euo pipefail
    ip link set lo up
    ip addr add 192.168.56.10/32 dev lo
    ip addr add 192.168.56.30/32 dev lo
    root=$1 scope=$2 port_max=$3 sbc_vcpus=$4 media_s=$5 local_rc2=$6 sbc_lifetime=$7 host=$8
    shift 8
    if [[ $scope == direct ]]; then
        exec /bin/bash "$root/routed_hold.sh" "$1" "$2" "$3" lo "${@:4}"
    fi
    ip addr add 192.168.56.20/32 dev lo
    generator_cpus=2,3
    if [[ $host == lightsail ]]; then generator_cpus=1; fi
    taskset -c "0-$((sbc_vcpus-1))" /bin/bash "$root/routed_sbc.sh" routed hold userspace "$host" "$sbc_lifetime" "$port_max" > local-sbc.log 2>&1 &
    sbc=$!
    trap "kill -TERM $sbc 2>/dev/null || true; wait $sbc || true" EXIT
    for ((attempt=0; attempt<60; attempt++)); do
        if grep -Fxq "READY SBC" local-sbc.log; then break; fi
        kill -0 "$sbc"
        sleep .1
    done
    grep -Fxq "READY SBC" local-sbc.log
    hold_rc=0
    taskset -c "$generator_cpus" prlimit --nofile="$7:$7" -- /bin/bash "$root/routed_hold.sh" "$1" "$2" "$3" local-bridge "${@:4}" || hold_rc=$?
    if [[ $local_rc2 ]]; then
        python3 -B lab/performance/routed_rc2.py after rc2 "$1" "$media_s" > rc2-after.json
        printf "RC2 PROOF %s\n" "$(cat rc2-after.json)"
    elif ((hold_rc == 0)); then
        python3 -B lab/rtpengine_ng.py list > local-ng.json
        python3 -c "import json; assert json.load(open(\"local-ng.json\"))[\"calls\"] == []"
    fi
    ((hold_rc == 0)) || exit "$hold_rc"
    printf "%s\n" "NG DRAINED"
' qualify "$root" "$scope" "$sbc_port_max" "$sbc_vcpus" "$media_s" "$local_rc2" "$sbc_lifetime" "$host" "$calls" "$caps" "$window" "$@" || rc=$?
snapshot > host.after
cmp host.before host.after
if ((rc == 0)); then printf 'TEARDOWN OK\n'; fi
exit "$rc"
