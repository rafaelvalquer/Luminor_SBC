#!/bin/bash
set -euo pipefail
umask 077

job=$1 host=$2 scope=$3 sbc_vcpus=$4 calls=$5 caps=$6 window=$7
shift 7
[[ $sbc_vcpus == 1 || $sbc_vcpus == 2 ]]
[[ $scope == direct || ( -f runtime.index &&
    ( ( $scope == local-bridge && $host == hostinger ) ||
      ( ( $scope == local-bridge || $scope == local-kernel ) && $host == lightsail && $sbc_vcpus == 1 ) ) ) ]]
if [[ $scope == local-kernel ]]; then
    [[ -w /proc/rtpengine/control && ! -e /proc/rtpengine/42 ]]
fi
[[ $job =~ ^[a-f0-9]{12}$ && $host =~ ^(hostinger|lightsail)$ ]]
if [[ $host == hostinger ]]; then
    export PATH="/var/tmp/luminor-p7-sipp377.RvuCFBmY/path:$PATH"
fi
root=$PWD
local_rc2=
if [[ -f rc2/profile.json ]]; then
    [[ $scope == local-bridge && $# == 4 ]]
    local_rc2=yes
    set -- "$@" rc2-local
fi
warmup=
if [[ $# == 5 && $5 == --aquecimento ]]; then
    [[ $host == lightsail && $sbc_vcpus == 1 && ! $local_rc2 &&
       ( $scope == local-bridge || $scope == local-kernel ) ]]
    warmup=yes
    set -- "${@:1:4}"
fi
capture_sink=
stored_capture_mib=
raw_capture_limit=
unset LUMINOR_PERF_LIGHTSAIL_KERNEL_CAPTURE_SINK LUMINOR_PERF_CAPTURE_GZIP LUMINOR_PERF_CAPTURE_RAW_BYTES
if [[ ( $# == 5 && $5 == --captura-sink ) || ( ( $# == 5 || $# == 6 ) && $5 == --captura-compacta ) ]]; then
    [[ $host,$scope,$sbc_vcpus == lightsail,local-kernel,1 && ! $local_rc2 && ! $warmup &&
       -f lab/performance/capture_sink.py ]]
    capture_sink=$5
    stored_capture_mib=${6:-}
    set -- "${@:1:4}"
fi
limits=$(python3 -B lab/performance/hold_plan.py node "$calls" "$caps" "$window" "$@")
read -r lifetime idle_min disk_min media_s ram_min sbc_port_max watch <<< "$limits"
if [[ $capture_sink == --captura-compacta ]]; then
    # O plano normal inclui somente o PCAP PCMA e a reserva nesta topologia.
    raw_capture_mib=$((disk_min / 1024 - $2))
    raw_capture_limit=$((raw_capture_mib * 1024 * 1024))
    if [[ $stored_capture_mib ]]; then
        [[ $stored_capture_mib =~ ^[1-9][0-9]{1,6}$ ]] &&
            ((stored_capture_mib >= 32 && stored_capture_mib <= raw_capture_mib))
        actual_limit=$(python3 -B -c 'import resource as r; print(r.getrlimit(r.RLIMIT_FSIZE)[0])')
        [[ $actual_limit == "$((stored_capture_mib * 1024 * 1024))" ]]
        sip_capture_mib=$(PYTHONPATH=lab/performance python3 -B -c 'from hold_plan import GZIP_SIP_CAPTURE_MIB; print(GZIP_SIP_CAPTURE_MIB)')
        disk_min=$(((stored_capture_mib + sip_capture_mib + $2) * 1024))
    fi
fi
if [[ $warmup ]]; then
    disk_min=$((disk_min + 8192))
    lifetime=$((lifetime + 35))
fi
if [[ -f socket-trace.index ]]; then
    [[ $host,$scope,$sbc_vcpus == lightsail,local-bridge,1 && ! $local_rc2 && ! $warmup && ! $capture_sink &&
       ( $window == 30 || $window == 60 ) && $calls -le 150 ]]
    disk_min=$((disk_min + 8192))
fi
disk=$(df -Pk . | awk 'NR==2 {print $4}')
ram=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
if (( disk < disk_min || ram < ram_min )); then
    printf 'FAIL_RESOURCE_LIMIT gerador com disco ou RAM abaixo da reserva: RAM %s/%s KiB, disco %s/%s KiB\n' \
        "$ram" "$ram_min" "$disk" "$disk_min" >&2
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
    if [[ $scope == local-kernel ]]; then
        [[ ! -e /proc/rtpengine/42 ]]
        nft -s -j list ruleset | sha256sum
    fi
}
snapshot > host.before
sha256sum "$(command -v sipp)" > sipp.sha256
sipp -v > sipp-version.log 2>&1 || true
grep -iq 'SIPp' sipp-version.log
rc=0
# Use o prazo do plano para manter o SBC ativo durante toda a coorte e a drenagem NG.
unshare --net /bin/bash -c '
    set -euo pipefail
    ip link set lo up
    ip addr add 192.168.56.10/32 dev lo
    ip addr add 192.168.56.30/32 dev lo
    root=$1 scope=$2 port_max=$3 sbc_vcpus=$4 media_s=$5 local_rc2=$6 sbc_lifetime=$7 host=$8 warmup=$9 capture_sink=${10} raw_capture_limit=${11}
    shift 11
    if [[ $scope == direct ]]; then
        exec /bin/bash "$root/routed_hold.sh" "$1" "$2" "$3" lo "${@:4}"
    fi
    ip addr add 192.168.56.20/32 dev lo
    generator_cpus=2,3
    if [[ $host == lightsail ]]; then generator_cpus=1; fi
    forwarding=userspace
    if [[ $scope == local-kernel ]]; then forwarding=kernel; fi
    if [[ $capture_sink ]]; then
        [[ $host,$scope,$sbc_vcpus == lightsail,local-kernel,1 &&
           $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" &&
           $(ip -o link show | wc -l) -eq 1 &&
           -z $(ip route show default) && -z $(ip -6 route show default) ]]
    fi
    taskset -c "0-$((sbc_vcpus-1))" /bin/bash "$root/routed_sbc.sh" routed hold "$forwarding" "$host" "$sbc_lifetime" "$port_max" > local-sbc.log 2>&1 &
    sbc=$!
    hold_pid=
    stop_children() {
        local child
        for child in "$hold_pid" "$sbc"; do
            if [[ $child ]]; then kill -TERM "$child" 2>/dev/null || true; fi
        done
        for child in "$hold_pid" "$sbc"; do
            if [[ $child ]]; then wait "$child" || true; fi
        done
    }
    trap stop_children EXIT
    for ((attempt=0; attempt<60; attempt++)); do
        if grep -Fxq "READY SBC" local-sbc.log; then break; fi
        kill -0 "$sbc"
        sleep .1
    done
    grep -Fxq "READY SBC" local-sbc.log
    hold_rc=0
    proof_rc=0
    hold_command=(taskset -c "$generator_cpus" prlimit --nofile="$7:$7" -- /bin/bash
                  "$root/routed_hold.sh" "$1" "$2" "$3" local-bridge "${@:4}")
    ng_drained() {
        local output=${1:-local-ng.json}
        python3 -B lab/rtpengine_ng.py list > "$output" &&
            python3 -c "import json,sys; r=json.load(open(sys.argv[1])); assert r[\"result\"]==\"ok\" and r[\"calls\"]==[] and not r.get(\"limit_reached\")" "$output"
    }
    if [[ $warmup ]]; then
        mkdir -m700 -- warmup
        ng_drained warmup/ng-before.json
        cp -- p0-uac.xml p0-uas.xml warmup/
        (
            cd -- warmup
            exec timeout --kill-after=2s 18s taskset -c "$generator_cpus" prlimit --nofile="$7:$7" -- \
                /bin/bash "$root/routed_generator.sh" 1 1 lo
        ) > warmup/generator.json 2> warmup/generator.log
        timeout --kill-after=1s 4s python3 -B lab/performance/hold_sip.py warmup/pilot.pcap \
            --calls 1 --window 1 --leg both > warmup/sip.json
        direct=$(timeout --kill-after=1s 2s tshark -n -r warmup/pilot.pcap \
            -Y "udp && ip.addr == 192.168.56.10 && ip.addr == 192.168.56.30" -T fields -e frame.number)
        if [[ $direct ]]; then
            echo "Aquecimento inválido: tráfego direto entre as pontas" >&2
            exit 1
        fi
        timeout --kill-after=1s 3s python3 -B lab/performance/bridge_internal_latency.py \
            warmup/pilot.pcap --calls 1 > warmup/routing.json
        ng_drained warmup/ng-after.json
        python3 -B -c "
import hashlib,json
from pathlib import Path
root = Path(\"warmup\")
names = (\"pilot.pcap\", \"capture.log\", \"generator.json\", \"rtp.json\", \"sip.json\", \"ng-before.json\", \"ng-after.json\", \"routing.json\")
digests = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in names}
routing = json.loads((root / \"routing.json\").read_bytes())
print(json.dumps(dict(chamadas=1, sessoes_ng_finais=0, sha256=digests, routing=routing)))
" > warmup/proof.json
        printf "WARMUP PROOF %s\\n" "$(cat warmup/proof.json)"
    fi
    if [[ ( $local_rc2 && $host == lightsail ) || $forwarding == kernel ]]; then
        if [[ $forwarding == kernel ]]; then export LUMINOR_PERF_LOCAL_KERNEL_PORT_MAX=$port_max; fi
        if [[ $capture_sink ]]; then export LUMINOR_PERF_LIGHTSAIL_KERNEL_CAPTURE_SINK=1; fi
        if [[ $capture_sink == --captura-compacta ]]; then
            export LUMINOR_PERF_CAPTURE_GZIP=1 LUMINOR_PERF_CAPTURE_RAW_BYTES="$raw_capture_limit"
        fi
        LUMINOR_PERF_DEFER_LOCAL_VALIDATION=1 "${hold_command[@]}" &
        hold_pid=$!
        while [[ ! -f capture.ready ]] && kill -0 "$hold_pid" 2>/dev/null; do sleep .1; done
        proof_rc=1
        if [[ -f capture.ready ]]; then
            if kill -0 "$sbc" 2>/dev/null; then
                proof_rc=0
                if [[ $local_rc2 ]]; then
                    python3 -B lab/performance/routed_rc2.py after rc2 "$1" "$media_s" > rc2-after.json || proof_rc=$?
                else
                    ng_drained || proof_rc=$?
                fi
                kill -TERM "$sbc" 2>/dev/null || true
            fi
            wait "$sbc" || true
            sbc=
            if ( [[ $forwarding == kernel && -e /proc/rtpengine/42 ]] ||
                 ss -H -lntu | awk "{print \$5}" | grep -Eq "^(192\.168\.56\.20:|127\.0\.0\.1:2223)" ); then
                echo "FAIL_RESOURCE_LIMIT listeners ou tabela das engines ainda ativos antes da análise" >&2
                proof_rc=1
            else
                : > validation.ready
            fi
        fi
        wait "$hold_pid" || hold_rc=$?
        hold_pid=
    else
        "${hold_command[@]}" || hold_rc=$?
        if [[ $local_rc2 ]]; then
            python3 -B lab/performance/routed_rc2.py after rc2 "$1" "$media_s" > rc2-after.json || proof_rc=$?
        fi
    fi
    ((proof_rc == 0)) || exit "$proof_rc"
    if [[ $local_rc2 ]]; then
        printf "RC2 PROOF %s\n" "$(cat rc2-after.json)"
    elif [[ $forwarding != kernel ]] && ((hold_rc == 0)); then
        ng_drained
    fi
    ((hold_rc == 0)) || exit "$hold_rc"
    if [[ -f socket-trace.index ]]; then
        kill -TERM "$sbc"
        trace_status=0
        wait "$sbc" || trace_status=$?
        sbc=
        ((trace_status == 0)) || exit "$trace_status"
        printf "SOCKET TRACE PROOF %s\\n" "$(cat socket-trace/proof.json)"
    fi
    printf "%s\n" "NG DRAINED"
' qualify "$root" "$scope" "$sbc_port_max" "$sbc_vcpus" "$media_s" "$local_rc2" "$lifetime" "$host" "$warmup" "$capture_sink" "$raw_capture_limit" "$calls" "$caps" "$window" "$@" || rc=$?
snapshot > host.after
cmp host.before host.after
if [[ $host == lightsail && ( $local_rc2 || $scope == local-kernel ) ]]; then
    memory=rc2-memory-final.txt
    if [[ $scope == local-kernel ]]; then memory=kernel-memory-final.txt; fi
    cgroup=$(awk -F: '$1 == "0" {print $3}' /proc/self/cgroup)
    if [[ ! $cgroup ]] || ! cat "/sys/fs/cgroup$cgroup/memory.events" > "$memory" ||
        ! awk '$1 ~ /^(oom|oom_kill|oom_group_kill)$/ {n++; if ($2 != 0) bad=1} END {exit(bad || n != 3)}' "$memory"; then
        echo "FAIL_RESOURCE_LIMIT análise RC.2 sem comprovação de memória íntegra" >&2
        rc=1
    fi
fi
if ((rc == 0)); then printf 'TEARDOWN OK\n'; fi
exit "$rc"
