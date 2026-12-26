#!/bin/bash
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe diretório dedicado}")
[[ $root == /tmp/luminor-codex-uring.* && -d $root && ! -e $root/plan.txt ]]
if [[ ${LAB_URING_LOCKED:-0} == 0 ]]; then
    exec flock -n /tmp/luminor-codex-v3-hostinger.lock \
        env LAB_URING_LOCKED=1 /bin/bash "$0" "$root"
fi
for process in opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada em uso: $process" >&2
        exit 1
    fi
done
[[ $(cat /proc/sys/kernel/io_uring_disabled) == 0 ]]
free_kib=$(df -Pk "$root" | awk 'NR == 2 {print $4}')
[[ $free_kib =~ ^[0-9]+$ && $free_kib -ge 3145728 ]]
tar -xf "$root/runner.tar" -C "$root"
printf '%s\n' '3 blocos ABBA independentes, Bridge PCMA c500 a 10 CAPS, 60 s sustentados' \
    'mesmo RTPengine; controle epoll compartilhado; candidato io_uring 512' \
    '4 pollers nas CPUs 0,1; SIPp nas CPUs 2,3; três amostras RTP' > "$root/plan.txt"
runtime=/tmp/luminor-25375d0-runtime
sha256sum "$runtime/bin/rtpengine" "$runtime/bin/opensips" /tmp/luminor-cps10-gen/sipp > "$root/binaries.sha256"

for block in 1 2 3; do
    index=0
    for mode in epoll uring uring epoll; do
        index=$((index + 1))
        tag="block$block-$index-$mode"
        options=()
        if [[ $mode == uring ]]; then
            options=(--rtpengine-io-uring --rtpengine-io-uring-buffers 512)
        fi
        printf '%s começou em %s\n' "$tag" "$(date -u +%FT%TZ)"
        rc=0
        unshare -n -- env -u LUMINOR_RTPENGINE_EXTRA_ARGS -u LUMINOR_RTPENGINE_IO_URING_BUFFERS \
            python3 -B "$root/benchmarks/capacity-cps10/generator/experiment.py" \
            --runtime "$runtime" --compile-trunks /tmp/luminor-cps10-src/engines/opensips/compile-trunks.py \
            --sipp /tmp/luminor-cps10-gen/sipp --sipp-lib-dir /tmp/luminor-cps10-gen/lib \
            --machine hostinger --mode bridge --calls 500 --caps 10 --window 60 \
            --sbc-cpus 0,1 --gen-cpus 2,3 --uac-cpus 2 --uas-cpus 3 --tcpdump-cpu 3 \
            --rtpengine-threads 4 "${options[@]}" --rtp-sample-count 3 --keep-full-pcap \
            --exploration --run-id "$tag" --out "$root/$tag" > "$root/$tag.log" 2>&1 || rc=$?
        [[ -s "$root/$tag/result.json" && -s "$root/$tag/manifest.sha256" ]]
        verdict=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["classification"])' \
            "$root/$tag/result.json")
        printf '%s\t%s\t%s\n' "$tag" "$rc" "$verdict" >> "$root/status.tsv"
        if grep -Fq 'RTPengine encerrou durante a carga' "$root/$tag/result.json"; then
            printf 'Interrompido após encerramento do RTPengine em %s\n' "$tag" >&2
            exit 4
        fi
        [[ $verdict != INVALID_CONFIGURATION ]]
    done
done
printf 'COMPLETE\n' > "$root/done"
