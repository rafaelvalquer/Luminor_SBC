#!/bin/bash
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe o diretório da prova}")
[[ $root == /tmp/luminor-codex-rc2.* && -d $root && ! -e $root/standard && ! -e $root/luminor ]]
if [[ ${LAB_RC2_LOCKED:-0} == 0 ]]; then
    exec flock -n /tmp/luminor-codex-v3-hostinger.lock \
        env LAB_RC2_LOCKED=1 /bin/bash "$0" "$root"
fi
for process in opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada em uso: $process" >&2
        exit 1
    fi
done
reference=/root/luminor-rc2/reference/lib/libbcg729.so.0
optimized=/root/luminor-rc2/optimized/lib/libbcg729.so.0
printf '%s  %s\n' d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d "$reference" \
    0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b "$optimized" | sha256sum -c
tar -xf "$root/runner.tar" -C "$root"
overall=0
for mode in standard luminor; do
    library=$reference
    if [[ $mode == luminor ]]; then library=$optimized; fi
    rc=0
    unshare -n -- python3 -B "$root/benchmarks/capacity-cps10/generator/experiment.py" \
        --runtime /tmp/luminor-25375d0-runtime \
        --compile-trunks /tmp/luminor-cps10-src/engines/opensips/compile-trunks.py \
        --sipp /tmp/luminor-cps10-gen/sipp --sipp-lib-dir /tmp/luminor-cps10-gen/lib \
        --machine hostinger --mode "$mode" --calls 64 --caps 10 --window 20 \
        --rc2-lib "$library" --g729-lib "$reference" \
        --sbc-cpus 0,1 --gen-cpus 2,3 --uac-cpus 2 --uas-cpus 3 --tcpdump-cpu 3 \
        --rtpengine-threads 2 --rtpengine-poller-per-thread --rtp-capture off \
        --qualification --out "$root/$mode" > "$root/$mode.log" 2>&1 || rc=$?
    printf '%s\t%s\n' "$mode" "$rc" >> "$root/status.tsv"
    [[ -s "$root/$mode/result.json" ]]
    if ((rc != 0)); then overall=1; fi
done
exit "$overall"
