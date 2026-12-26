#!/bin/bash
set -Eeuo pipefail
umask 077
mkdir /tmp/suite /tmp/inputs
tar -xf /suite.tar -C /tmp/suite
tar -xzf /inputs.tar.gz -C /tmp/inputs
probe=/repo/research/performance-lab-v3/transcoding/direction_probe.py
run() {
    local codec=$1 direction=$2 variant=$3 calls=$4 status=0
    local name="$codec-$direction-$variant-c$calls"
    python3 -B "$probe" --platform ryzen --suite /tmp/suite --inputs /tmp/inputs \
        --out "/tmp/$name" --codec "$codec" --direction "$direction" --variant "$variant" \
        --calls "$calls" > "/evidence/$name.log" 2>&1 || status=$?
    if [[ -d /tmp/$name ]]; then
        cp -a "/tmp/$name" /evidence/
    fi
    printf '%s\t%s\n' "$name" "$status" >> /evidence/exit-codes.tsv
    python3 - "/evidence/$name/piloto.json" <<'PY'
import json
import sys
with open(sys.argv[1]) as stream:
    report = json.load(stream)
print(report["codec"], report["sentido_g729"], report["engine"], report["status"], flush=True)
raise SystemExit(int(report["status"] not in ("PASS_FUNCIONAL", "PASS_EXPLORATORIO", "FAIL_P99_INTERNO")))
PY
}
if [[ ${1:-} != --cohorts ]]; then
    run PCMA encoder reference 1
fi
if [[ ${1:-} == --smoke ]]; then
    exit 0
fi
for codec in PCMA PCMU; do
    for direction in encoder decoder; do
        for variant in reference optimized; do
            run "$codec" "$direction" "$variant" 10
        done
    done
done
