#!/bin/bash
# Uma rodada válida de telefonia, com coleta passiva de processos próprios.
set -Eeuo pipefail
umask 077
root=$(realpath -e -- "${1:?informe o diretório do ensaio}")
[[ $root == /tmp/luminor-codex-p2.* && -d $root && ! -e $root/result ]]
identity_count=${2:-}
seed=${3:-}
identity_args=()
window=60
case "$identity_count" in
    '')
        [[ -z $seed ]]
        ;;
    1|10|100|1024)
        # 65 s de janela permitem programar as 1024 origens a 10 CAPS.
        window=65
        identity_args=(--uac-identity-count "$identity_count")
        if [[ -n $seed ]]; then
            [[ $seed =~ ^[0-9]{1,10}$ ]]
            identity_args+=(--uac-identity-seed "$seed")
        fi
        ;;
    *) exit 2 ;;
esac
if [[ ${LAB_P2_LOCKED:-0} == 0 ]]; then
    exec flock -n /tmp/luminor-codex-v3-hostinger.lock \
        env LAB_P2_LOCKED=1 /bin/bash "$0" "$root" "$identity_count" "$seed"
fi
for process in opensips rtpengine sipp; do
    if pgrep -x "$process" >/dev/null; then
        echo "Bancada em uso: $process" >&2
        exit 1
    fi
done
library=/root/luminor-rc2/optimized/lib/libbcg729.so.0
ref_library=/root/luminor-rc2/reference/lib/libbcg729.so.0
observer="$root/research/performance-lab-v3/opensips"
tar -xf "$root/observer.tar" -C "$root"
python3 -B "$observer/watch_threads.py" --help >/dev/null
printf '%s  %s\n' 0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b "$library" \
    d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d "$ref_library" | sha256sum -c
tar -xf "$root/runner.tar" -C "$root"
unshare -n -- python3 -B "$root/benchmarks/capacity-cps10/generator/experiment.py" \
    --runtime /tmp/luminor-25375d0-runtime \
    --compile-trunks /tmp/luminor-cps10-src/engines/opensips/compile-trunks.py \
    --sipp /tmp/luminor-cps10-gen/sipp --sipp-lib-dir /tmp/luminor-cps10-gen/lib \
    --machine hostinger --mode luminor --calls 350 --caps 10 --window "$window" \
    --rc2-lib "$library" --g729-lib "$ref_library" \
    --sbc-cpus 0,1 --gen-cpus 2,3 --uac-cpus 2 --uas-cpus 3 --tcpdump-cpu 3 \
    --rtpengine-threads 4 --rtp-sample-count 3 --keep-full-pcap \
    --exploration --out "$root/result" "${identity_args[@]}" > "$root/bench.log" 2>&1 &
benchmark=$!

anchor_line=$(python3 - "$root/result/sampler.jsonl" <<'PY'
import json
import sys
import time
from pathlib import Path

sampler = Path(sys.argv[1])
deadline = time.monotonic() + 40
while time.monotonic() < deadline:
    if sampler.exists():
        for line in sampler.read_bytes().splitlines(keepends=True):
            if not line.endswith(b"\n"):
                continue
            sample = json.loads(line)
            if sample.get("process_scope") != "pid_start_ticks_tree_session":
                continue
            roots = {(p.get("scope_root_pid"), p.get("scope_root_start_ticks"))
                     for p in sample.get("processes", []) if p.get("comm") == "opensips"}
            if len(roots) == 1:
                pid, ticks = roots.pop()
                if isinstance(pid, int) and isinstance(ticks, int):
                    print(sample["ts_mono"], f"{pid}:{ticks}")
                    raise SystemExit(0)
    time.sleep(0.2)
raise SystemExit(1)
PY
) || anchor_line=""

watch_status=2
if [[ -n $anchor_line ]]; then
    printf '%s\n' "$anchor_line" > "$root/anchor.txt"
    read -r anchor identity <<< "$anchor_line"
    watch_status=0
    taskset -c 3 python3 -B "$observer/watch_threads.py" \
        --sampler "$root/result/sampler.jsonl" --out "$root/threads.jsonl" \
        --opensips-root "$identity" --anchor-mono "$anchor" \
        --at 20 --at 36 --at 50 --at 70 --at 90 > "$root/watch.log" 2>&1 || watch_status=$?
fi
printf '%s\n' "$watch_status" > "$root/watch.status"
benchmark_status=0
wait "$benchmark" || benchmark_status=$?
printf '%s\n' "$benchmark_status" > "$root/bench.status"
exit "$benchmark_status"
