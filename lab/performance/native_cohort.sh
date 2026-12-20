#!/usr/bin/env bash
# Coortes isoladas do candidato pareado em unidade transitória nativa.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/sbin:/usr/bin:/sbin:/bin

self=$(realpath -e -- "$0")
repo=$(cd -- "$(dirname -- "$self")/../.." && pwd -P)
mode=launch
if [[ ${1:-} == --worker ]]; then
    mode=worker
    shift
fi
[[ ( $mode == launch && $# == 6 ) || ( $mode == worker && $# == 7 ) ]]
machine=$1 runtime=$(realpath -e -- "$2") inputs=$(realpath -e -- "$3")
out=$(realpath -m -- "$4") profile=$5 calls=$6
[[ $calls =~ ^[1-9][0-9]{0,2}$ ]]
[[ $out == "$repo"/evidence/* && $out =~ ^[a-zA-Z0-9_./-]+$ ]]
[[ $(dirname -- "$out") == "$repo/evidence" ]]
[[ -f $runtime && -d $inputs && -d $repo/evidence && $(stat -c %a "$repo") == 700 ]]

case "$machine" in
    lightsail)
        [[ $repo =~ ^/home/[a-z_][a-z0-9_-]*/luminor-lab/rc2-passload[.][A-Za-z0-9]{8}$ ]]
        cpus=0,1
        platform=(--lightsail-local)
        memory=130M reserve=64 minimum_ram=163840 minimum_disk=1200000
        ;;
    hostinger)
        [[ $repo =~ ^/var/tmp/luminor-perf-cohort[.][A-Za-z0-9]{8}$ ]]
        cpus=0,1,2,3
        platform=()
        memory=600M reserve=1024 minimum_ram=1677722 minimum_disk=1310720
        tool_stage=/var/tmp/luminor-p7-sipp377.RvuCFBmY
        [[ -x $tool_stage/path/sipp && -x $tool_stage/path/tshark && -x $tool_stage/path/tcpdump ]]
        export PATH="$tool_stage/path:$PATH"
        ;;
    *) exit 2 ;;
esac

case "$profile" in
    pcmu|g722|g729|opus)
        limit=150
        if [[ $machine == hostinger ]]; then
            limit=496
            if [[ $profile == opus ]]; then limit=176; fi
        fi
        (( calls >= 2 && calls <= limit ))
        entry=pcmu_load.py
        args=(--codec "${profile^^}")
        ;;
    standard-pcmu|standard-g722|standard-opus)
        limit=50
        if [[ $machine == hostinger ]]; then limit=150; fi
        (( calls >= 2 && calls <= limit ))
        entry=standard_transcoding_load.py
        codec=${profile#standard-}
        args=(--codec-destino "${codec^^}")
        ;;
    tcp-pcma)
        (( calls <= 50 ))
        entry=transport_cohort.py
        args=()
        ;;
    tls-pcma)
        (( calls <= 25 ))
        entry=transport_tls.py
        args=()
        ;;
    sdes-ingress|sdes-egress|sdes-both)
        (( calls <= 25 ))
        entry=secure_cohort.py
        args=(--perfil "$profile")
        ;;
    direction-*)
        [[ $profile =~ ^direction-(pcma|pcmu)-(encoder|decoder)-(reference|optimized)$ ]]
        (( calls <= 25 ))
        IFS=- read -r _ codec sense engine <<< "$profile"
        entry=rc2_direction_probe.py
        args=(--codec "${codec^^}" --sentido "$sense" --engine "$engine")
        ;;
    *) exit 2 ;;
esac

file_mib=64
if [[ $machine == hostinger && ( $calls -gt 150 || ( $profile == standard-* && $calls -gt 50 ) ) ]]; then
    memory=1G minimum_ram=2097152 minimum_disk=2097152
    file_mib=$((calls / 4 + 16))
fi

if [[ $mode == launch ]]; then
    [[ ! -e $out && -O $repo && $(stat -c %a "$repo/evidence") == 700 ]]
    mkdir -m 700 -- "$out"
    unit="luminor-perf-generator-$(python3 -c 'import secrets; print(secrets.token_hex(6))').service"
    printf '%s\n' "$unit" > "$out/unit"
    privilege=()
    if (( EUID != 0 )); then privilege=(sudo -n); fi
    worker_locks=(/usr/bin/flock -n -E 75 /run/luminor-p7-native.lock)
    if [[ $machine == lightsail ]]; then
        lock="$HOME/luminor-lab/aws-suite.lock"
        [[ -f $lock ]]
        worker_locks=(/usr/bin/flock -n -E 75 "$lock" "${worker_locks[@]}")
    fi
    unit_options=()
    if [[ $profile == tls-pcma || $profile == sdes-* ]]; then
        unit_options=(-p "RuntimeDirectory=${unit%.service}" -p RuntimeDirectoryMode=0700)
    fi
    exec "${privilege[@]}" systemd-run --unit="$unit" --wait --pipe --collect \
        "${unit_options[@]}" -p RuntimeMaxSec=100s -p TimeoutStopSec=12s -p KillMode=control-group \
        -p TasksMax=512 -p MemoryMax="$memory" -p LimitFSIZE="${file_mib}M" -p UMask=0077 \
        "${worker_locks[@]}" /bin/bash "$self" --worker \
        "$machine" "$runtime" "$inputs" "$out" "$profile" "$calls" "$unit"
fi

unit=$7
[[ $EUID == 0 && ${INVOCATION_ID:-} && $unit =~ ^luminor-perf-generator-[a-f0-9]{12}[.]service$ ]]
[[ -d $out && ! -e $out/rodada ]]
cd -- "$out"

snapshot() {
    ip -br address | sort
    ip -4 route show default
    ip -6 route show default | sed -E 's/ expires [0-9]+sec//g'
    ss -H -lntu | awk '{print $1,$5}' | sort
    if command -v nft >/dev/null; then
        nft -s -j list ruleset | sha256sum
    else
        [[ $machine == hostinger ]]
        iptables-save | sed '/^#/d' | sha256sum
        ip6tables-save | sed '/^#/d' | sha256sum
    fi
    if [[ $machine == lightsail ]]; then systemctl is-active luminor-sbc-alpha.target; fi
}

finish() {
    local status=$?
    trap - EXIT
    snapshot > host.after || status=1
    cmp -s host.before host.after || status=1
    if [[ -e rodada/call.pcap ]]; then sha256sum rodada/call.pcap > capture.sha256 || status=1; fi
    if [[ -e rodada/piloto.json ]]; then sha256sum rodada/piloto.json > report.sha256 || status=1; fi
    group=$(sed -n 's/^0::\///p' /proc/self/cgroup)
    if [[ $group ]]; then
        cg="/sys/fs/cgroup/$group"
        cat "$cg/memory.events" > memory.events || status=1
        cat "$cg/pids.events" > pids.events || status=1
        awk '$1 ~ /^oom(_kill|_group_kill)?$/ && $2 != 0 { exit 1 }' memory.events || status=1
        awk '$1 == "max" && $2 != 0 { exit 1 }' pids.events || status=1
    else
        status=1
    fi
    if (( status == 0 )); then
        [[ -s rodada/piloto.json && -s rodada/call.pcap && -s capture.sha256 && -s report.sha256 ]] || status=1
    fi
    printf '%s\n' "$status" > exit-status
    exit "$status"
}

snapshot > host.before
trap finish EXIT
trap 'exit 124' TERM INT HUP
[[ $(df -Pk . | awk 'NR==2{print $4}') -ge $minimum_disk ]]
[[ $(awk '/^MemAvailable:/{print $2}' /proc/meminfo) -ge $minimum_ram ]]
python3 -B "$repo/lab/performance/routed_resource.py" "$unit" "$reserve" > memory-limit
media_env=()
if [[ $machine == hostinger && $profile == sdes-* ]]; then
    [[ -d $repo/sdes-wheels ]]
    # Hostinger Debian 13 does not ship the Python SRTP binding. Unpack only pinned
    # public wheels into the private run directory, without changing the system Python.
    [[ $(/usr/bin/python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")') == 3.13 ]]
    wheels=$repo/sdes-wheels
    cffi=cffi-1.17.1-cp313-cp313-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
    parser=pycparser-2.22-py3-none-any.whl
    srtp=pylibsrtp-0.12.0-cp39-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
    printf '%s  %s\n' \
        dd398dbc6773384a17fe0d3e7eeb8d1a21c2200473ee6806bb5e6a8e62bb73dd "$wheels/$cffi" \
        c3702b6d3dd8c7abc1afa565d7e63d53a1d0bd86cdc24edd75470f4de499cfcc "$wheels/$parser" \
        33e3e223102989b71f07e1deeb804170ed53fb4e1b283762eb031bd45bb425d4 "$wheels/$srtp" \
        | sha256sum -c --strict - > sdes-wheels.sha256
    mkdir -m 700 -- "$out/sdes-python"
    for wheel in "$cffi" "$parser" "$srtp"; do
        /usr/bin/python3 -B -m zipfile -e "$wheels/$wheel" "$out/sdes-python"
    done
    media_env=(/usr/bin/env "PYTHONPATH=$out/sdes-python")
fi
if [[ $machine == hostinger && ( $profile == opus || $profile == standard-opus ) ]]; then
    [[ -x $repo/tools/path/text2pcap ]]
    printf '%s  %s\n' 02e998bdafce3f031c9467344603cd9406f4148fb7337ede8593df17a840940b "$repo/tools/bin/text2pcap" \
        621e97f23655dbf2727873b7717e3b65ae8c734f84a0848f88c21edb95202357 "$repo/tools/lib/libopus.so.0" | sha256sum -c --strict - > opus-tools.sha256
    media_env=(/usr/bin/env "PATH=$repo/tools/path:$PATH" "LD_LIBRARY_PATH=$repo/tools/lib")
fi
/usr/bin/unshare --net /usr/bin/taskset -c "$cpus" "${media_env[@]}" /usr/bin/python3 -B -u "$repo/lab/performance/$entry" \
    "${platform[@]}" --runtime "$runtime" --inputs "$inputs" --evidencias "$out/rodada" \
    --chamadas "$calls" "${args[@]}"
