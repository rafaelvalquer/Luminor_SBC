#!/bin/bash
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe o diretório do canário}")
[[ $root == /tmp/luminor-codex-v3.* && -d $root && ! -e $root/result ]]

if [[ ${CANARY_IN_NETNS:-0} == 0 ]]; then
    for process in opensips rtpengine sipp; do
        if pgrep -x "$process" >/dev/null; then
            echo "A bancada Hostinger já tem processo ativo: $process" >&2
            exit 1
        fi
    done
    tar -xf "$root/runner.tar" -C "$root"
    exec flock -n /tmp/luminor-codex-v3-hostinger.lock \
        unshare -n -- env CANARY_IN_NETNS=1 /bin/bash "$0" "$root"
fi

[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
ip link set lo up
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
runtime=/tmp/luminor-25375d0-runtime
exec python3 -B "$root/benchmarks/capacity-cps10/generator/experiment.py" \
    --runtime "$runtime" \
    --compile-trunks /tmp/luminor-cps10-src/engines/opensips/compile-trunks.py \
    --sipp /tmp/luminor-cps10-gen/sipp --sipp-lib-dir /tmp/luminor-cps10-gen/lib \
    --machine hostinger --mode bridge --calls 64 --caps 10 --window 20 \
    --sbc-cpus 0,1 --gen-cpus 2,3 --uac-cpus 2 --uas-cpus 3 --tcpdump-cpu 3 \
    --rtpengine-threads 2 --rtpengine-poller-per-thread --rtp-sample-count 3 \
    --qualification --keep-full-pcap --out "$root/result"
