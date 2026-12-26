#!/usr/bin/env bash
# Patamares Bridge PCMA no par veth privado da bancada Ryzen.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/../../.." && pwd)
cd -- "$repo"
if [[ ${1:-} != --isolado ]]; then
    [[ $# -ge 2 && $# -le 3 && $EUID == 0 ]] || {
        printf 'Uso (root): %s SAÍDA RUNTIME [c10|c128|c128-shards-drain]\n' "$0" >&2
        exit 2
    }
    profile=${3:-c10}
    case $profile in
        c10) scratch_kib=131072; output_kib=131072 ;;
        c128|c128-shards-drain) scratch_kib=1310720; output_kib=262144 ;;
        *) printf 'Patamar desconhecido: %s\n' "$profile" >&2; exit 2 ;;
    esac
    out=$(realpath -m -- "$1")
    runtime=$(realpath -e -- "$2")
    exec 9>>/dev/shm/luminor-epoll-abba.lock
    flock -n 9
    if pgrep -x 'sipp|opensips|rtpengine' >/dev/null; then
        printf 'Bancada ocupada.\n' >&2
        exit 1
    fi
    check_space() {
        local volume=$1 needed=$2 blocks
        blocks=$(df -Pk -- "$volume" | awk 'END {print $4}')
        [[ $blocks =~ ^[0-9]+$ && $blocks -ge $needed ]] || {
            printf 'Espaço insuficiente em %s.\n' "$volume" >&2
            exit 1
        }
    }
    check_space /dev/shm "$scratch_kib"
    check_space "$(dirname -- "$out")" "$output_kib"
    mkdir -- "$out"
    scratch=$(mktemp -d /dev/shm/luminor-p5.XXXXXXXX)
    printf '%s\n' "$scratch" > "$out/scratch"
    rc=0
    timeout --kill-after=15 160 unshare --pid --fork --kill-child --mount-proc \
        bash "$repo/research/performance-lab-v3/network/run_veth_bridge.sh" --isolado "$scratch/trial" "$runtime" "$profile" \
        > "$out/launcher.log" 2>&1 || rc=$?
    printf '%s\n' "$rc" > "$out/launcher-status"
    if [[ $profile != c10 ]]; then
        trial="$scratch/trial"
        cp -- "$out/launcher-status" "$out/launcher.log" "$trial/"
        : > "$trial/audit-errors.log"
        if [[ $rc == 0 ]]; then
            if python3 -B "$repo/research/performance-lab-v3/network/audit_veth_bridge.py" "$trial" \
                    > "$trial/audit.tmp" 2> "$trial/audit-errors.log"; then
                mv -- "$trial/audit.tmp" "$trial/audit.json"
            else
                if [[ $profile == c128-shards-drain && -s $trial/audit.tmp ]]; then
                    mv -- "$trial/audit.tmp" "$trial/audit.json"
                else
                    rm -f -- "$trial/audit.tmp"
                fi
                rc=1
            fi
        fi
        printf '%s\n' "$rc" > "$trial/result-status"
        (cd -- "$trial" && find . -type f ! -path ./manifest.sha256 -print0 |
            sort -z | xargs -0 sha256sum > manifest.sha256)
        archive="$scratch/trial.tar.gz"
        tar -C "$trial" -czf "$archive" .
        tar -C "$trial" -dzf "$archive"
        archive_bytes=$(stat -c %s -- "$archive")
        check_space "$out" "$(( (archive_bytes + 1023) / 1024 + 1024 ))"
        cp -- "$archive" "$out/trial.tar.gz.tmp"
        cmp -- "$archive" "$out/trial.tar.gz.tmp"
        mv -- "$out/trial.tar.gz.tmp" "$out/trial.tar.gz"
        (cd -- "$out" && sha256sum trial.tar.gz > archive.sha256)
        cp -- "$trial/audit-errors.log" "$trial/result-status" "$out/"
        if [[ -f $trial/audit.json ]]; then
            cp -- "$trial/audit.json" "$out/"
        fi
        [[ $scratch == /dev/shm/luminor-p5.* && -d $trial && ! -L $scratch ]]
        rm -r -- "$scratch"
        exit "$rc"
    fi
    cp -a -- "$scratch/trial/." "$out/"
    diff -qr -x scratch -x launcher.log -x launcher-status -- "$scratch/trial" "$out"
    [[ $scratch == /dev/shm/luminor-p5.* && -d $scratch/trial && ! -L $scratch ]]
    rm -r -- "$scratch"
    if [[ $rc == 0 ]]; then
        if python3 -B "$repo/research/performance-lab-v3/network/audit_veth_bridge.py" "$out" > "$out/audit.tmp"; then
            mv -- "$out/audit.tmp" "$out/audit.json"
        else
            rm -f -- "$out/audit.tmp"
            rc=1
        fi
    fi
    (cd -- "$out" && find . -type f ! -path ./manifest.sha256 -print0 | sort -z | xargs -0 sha256sum > manifest.sha256)
    exit "$rc"
fi

[[ $# == 4 && $$ == 1 && $EUID == 0 ]]
out=$2
runtime=$3
profile=$4
drain_args=()
case $profile in
    c10)  calls=10; caps=2; window=60; shards=1; uac=24; uas=26 ;;
    c128|c128-shards-drain) calls=128; caps=10; window=30; shards=4; uac=24,26; uas=28,30 ;;
    *) exit 2 ;;
esac
if [[ $profile == c128-shards-drain ]]; then drain_args=(--p5-veth-drain "$out/sbc.pcap"); fi
native_args=()
case ${LUMINOR_P6_RECV_BATCH:-0} in
    0) ;;
    1) native_args=(--rtpengine-p6-recv-batch) ;;
    *) printf 'LUMINOR_P6_RECV_BATCH exige 0 ou 1.\n' >&2; exit 2 ;;
esac
if [[ ${LUMINOR_P6_TRACEFS:-} || ${LUMINOR_P6_TID_HELPER:-} ]]; then
    native_args+=(--rtpengine-p6-tracefs "${LUMINOR_P6_TRACEFS:?}" "${LUMINOR_P6_TID_HELPER:?}")
fi
tool=research/performance-lab-v3/network/snapshot_network.py
mkdir -- "$out"
host_ns=$(readlink /proc/self/ns/net)
host_state() {
    ip -j link show
    ip -j addr show
    ip -j route show table all
    ip -j -6 route show table all
}
host_state > "$out/host.before"
sbc= gen= sbc_cap= gen_cap= ng_cap= runner=
cleanup() {
    rc=$?
    trap - EXIT
    for pid in "$runner" "$ng_cap" "$sbc_cap" "$gen_cap" "$sbc" "$gen"; do
        if [[ $pid ]]; then
            kill -TERM "$pid" 2>/dev/null || true
            wait "$pid" || true
        fi
    done
    host_state > "$out/host.after" || rc=1
    cmp "$out/host.before" "$out/host.after" || rc=1
    printf '%s\n' "$rc" > "$out/exit-status"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 124' HUP INT TERM
wait_net() {
    local pid=$1 current deadline=$((SECONDS + 5))
    while ((SECONDS < deadline)); do
        current=$(readlink "/proc/$pid/ns/net") || return 1
        if [[ $current != "$host_ns" ]]; then return; fi
        sleep .05
    done
    return 1
}
unshare --net sleep 180 9>&- &
sbc=$!
unshare --net sleep 180 9>&- &
gen=$!
wait_net "$sbc"
wait_net "$gen"
test "$(readlink "/proc/$sbc/ns/net")" != "$(readlink "/proc/$gen/ns/net")"
sbc_run() { nsenter -t "$sbc" -n "$@" 9>&-; }
gen_run() { nsenter -t "$gen" -n "$@" 9>&-; }
sbc_run ip link add sbcv type veth peer name genv netns "$gen"
sbc_run ip link set lo up
gen_run ip link set lo up
sbc_run ip addr add 192.168.56.20/24 dev sbcv
gen_run ip addr add 192.168.56.10/24 dev genv
sbc_run ip link set sbcv up
gen_run ip addr add 192.168.56.30/32 dev genv
for ((index=1; index<shards; index++)); do
    gen_run ip addr add "192.168.56.$((100 + index))/32" dev genv
    gen_run ip addr add "192.168.56.$((150 + index))/32" dev genv
done
gen_run ip link set genv up
sbc_run ip -j -d link show dev sbcv > "$out/sbc-link.json"
gen_run ip -j -d link show dev genv > "$out/gen-link.json"
sbc_run ip -j route > "$out/sbc-route.json"
gen_run ip -j route > "$out/gen-route.json"
sbc_idx=$(python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["ifindex"])' < "$out/sbc-link.json")
gen_idx=$(python3 -c 'import json, sys; print(json.load(sys.stdin)[0]["ifindex"])' < "$out/gen-link.json")
nsenter -t "$sbc" -n taskset -c 12 tcpdump -Z root -i sbcv -n --immediate-mode -U -B 32768 -s 0 -w "$out/sbc.pcap" 'ip and udp and host 192.168.56.20' 9>&- > "$out/sbc-tcpdump.log" 2>&1 &
sbc_cap=$!
nsenter -t "$gen" -n taskset -c 8 tcpdump -Z root -i genv -n --immediate-mode -U -B 32768 -s 0 -w "$out/gen.pcap" 'ip and udp and host 192.168.56.20' 9>&- > "$out/gen-tcpdump.log" 2>&1 &
gen_cap=$!
deadline=$((SECONDS + 5))
until grep -q 'listening on sbcv' "$out/sbc-tcpdump.log" && grep -q 'listening on genv' "$out/gen-tcpdump.log"; do
    ((SECONDS < deadline)) || exit 1
    sleep .05
done
snap() {
    local phase=$1
    nsenter -t "$sbc" -n taskset -c 12 python3 -B "$tool" snapshot --device sbcv --kind veth --expect-ifindex "$sbc_idx" --out "$out/sbc-$phase.json" 9>&- &
    local first=$!
    nsenter -t "$gen" -n taskset -c 8 python3 -B "$tool" snapshot --device genv --kind veth --expect-ifindex "$gen_idx" --out "$out/gen-$phase.json" 9>&- &
    local second=$!
    local status=0
    wait "$first" || status=1
    wait "$second" || status=1
    return "$status"
}
nsenter -t "$sbc" -n taskset -c 14 tcpdump -Z root -i lo -n --immediate-mode -U -B 32768 -s 0 -w "$out/ng.pcap" 'udp port 2223' 9>&- > "$out/ng-tcpdump.log" 2>&1 &
ng_cap=$!
deadline=$((SECONDS + 5))
until grep -q 'listening on lo' "$out/ng-tcpdump.log"; do
    ((SECONDS < deadline))
    sleep .05
done
nsenter -t "$sbc" -n taskset -c 14 python3 -B benchmarks/capacity-cps10/generator/experiment.py \
    --runtime "$runtime" --compile-trunks "$PWD/engines/opensips/compile-trunks.py" \
    --sipp "$(command -v sipp)" --machine ryzen-wsl2-veth --mode bridge --run-id "p5-veth-$profile" \
    --calls "$calls" --caps "$caps" --window "$window" --settle 5 --shards "$shards" \
    --sbc-cpus 16,18,20,22 --gen-cpus "$uac,$uas" --uac-cpus "$uac" --uas-cpus "$uas" \
    --tcpdump-cpu 14 --tcpdump-user root --rtpengine-threads 4 \
    --capture sip --rtp-capture off --keep-full-pcap --exploration --sipp-no-stdin \
    --veth-generator-netns "/proc/$gen/ns/net" --out "$out/bridge" "${drain_args[@]}" "${native_args[@]}" \
    9>&- > "$out/runner.log" 2>&1 &
runner=$!
deadline=$((SECONDS + 35))
until [[ -f $out/bridge/veth-window.json ]]; do
    ((SECONDS < deadline))
    kill -0 "$runner"
    sleep .1
done
wait_edge() {
    python3 -B - "$out/bridge/veth-window.json" "$1" <<'PY'
import json
import pathlib
import sys
import time
edge = json.loads(pathlib.Path(sys.argv[1]).read_text())[sys.argv[2] + "_epoch"]
delay = edge - time.time()
if delay < -0.25:
    raise SystemExit("A borda da janela já passou")
time.sleep(max(0, delay))
print(edge, time.time_ns(), time.monotonic_ns())
PY
}
wait_edge start > "$out/start-edge.log"
snap before
wait_edge end > "$out/end-edge.log"
snap after
wait "$runner"; runner=
sleep .25
for key in sbc_cap gen_cap ng_cap; do
    kill -INT "${!key}"
    wait "${!key}"
    printf -v "$key" '%s' ''
done
for side in sbc gen ng; do
    grep -qx '0 packets dropped by kernel' "$out/$side-tcpdump.log"
done
for side in sbc gen; do
    python3 -B "$tool" compare "$out/$side-before.json" "$out/$side-after.json" --out "$out/$side-delta.json"
done
