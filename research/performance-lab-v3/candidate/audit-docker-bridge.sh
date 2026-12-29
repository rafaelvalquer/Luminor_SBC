#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 1 ]]; then
    printf '%s\n' 'Uso: bash audit-docker-bridge.sh DIRETORIO_DA_RODADA' >&2
    exit 2
fi
lab=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
run=$(cd -- "$1" && pwd)
[[ -f $run/bridge/manifest.sha256 && -f $run/wire/manifest.sha256 ]]
out=$(mktemp -d -- "$run/audit.XXXXXXXX")
printf '%s\n' "$out"
sha256sum -- "$lab/candidate/audit-docker-bridge.sh" \
    "$lab/multi-instance/audit_delete_rtp_counters.py" \
    "$lab/multi-instance/audit_p4_rtp_headers.py" \
    "$lab/regression-tests/audit_pcma_payload.py" > "$out/auditor-sources.sha256"

failed=0
record() {
    local name=$1 status=0
    shift
    "$@" > "$out/$name.out" 2> "$out/$name.stderr" || status=$?
    printf '%s\t%s\n' "$name" "$status" >> "$out/gates.tsv"
    if ((status != 0)); then failed=1; fi
}

cd -- "$run/bridge"
record manifest sha256sum --strict --check manifest.sha256
if ((failed)); then exit "$failed"; fi

record delete python3 -B "$lab/multi-instance/audit_delete_rtp_counters.py" "$run/bridge"
mode=$(python3 -B -c 'import json; print(json.load(open("result.json"))["mode"])')
for sample in 1 2 3; do
    if [[ $mode == standard || $mode == luminor ]]; then
        record "payload-$sample" python3 -B "$lab/candidate/audit_codec_audio.py" "$run/bridge" --sample "$sample"
    else
        record "payload-$sample" python3 -B "$lab/regression-tests/audit_pcma_payload.py" "$run/bridge" --sample "$sample"
    fi
done
record wire python3 -B "$lab/multi-instance/audit_p4_rtp_headers.py" "$run/bridge" "$run/wire"
record result python3 -B - "$run/bridge/result.json" <<'PY'
import json
from pathlib import Path
import sys

classification = json.loads(Path(sys.argv[1]).read_bytes())["classification"]
print(classification)
raise SystemExit(classification != "PASS")
PY
exit "$failed"
