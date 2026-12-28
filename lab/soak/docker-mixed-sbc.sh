#!/bin/bash
set -euo pipefail
runtime=/runtime
bench=$(cd -- "$(dirname -- "$0")" && pwd -P)
duration=${1:?pass pilot duration or 259200}
[[ $duration == 60 || $duration == 259200 ]]
export LD_LIBRARY_PATH="$runtime/lib:$runtime/modules" PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$runtime/lab"
cd /evidence
umask 077
[[ ! -e sbc-ready && ! -e soak-result.json && ! -e sbc-failed.exit &&
   ! -e sbc-run-exit-code.txt &&
   ! -e /generator-results/run-exit-code.txt ]]
media= sip= sample=
cleanup() {
    local status=$? pid
    if ((status != 0)); then
        if ! { printf '%s\n' "$status" > sbc-failed.exit.tmp && mv -f sbc-failed.exit.tmp sbc-failed.exit; }; then
            printf 'Failed to publish the SBC exit status\n' >&2
        fi
    fi
    for pid in "$sample" "$sip" "$media"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; fi
    done
    for pid in "$sample" "$sip" "$media"; do
        if [[ $pid ]]; then wait "$pid" || true; fi
    done
    printf '%s\n' "$status" > sbc-run-exit-code.tmp
    mv -f sbc-run-exit-code.tmp sbc-run-exit-code.txt
}
trap cleanup EXIT
trap 'exit 124' TERM INT
topology=$(python3 "$bench/soak_topology.py")
read -r sbc_ip _ <<< "$topology"
PYTHONPATH="$bench:$PYTHONPATH" python3 - "$runtime" <<'PY'
from pathlib import Path
import sys
from soak_topology import render_config
runtime = Path(sys.argv[1])
config = render_config((runtime / 'opensips-example.cfg').read_text())
config = config.replace('$sp == 5060', '($sp == 5060 || $sp == 5061)')
marker = '    $rtp_relay_peer = "replace-origin replace-session-connection";'
assert config.count(marker) == 1
config = config.replace(marker, '''    if ($rU == "7001") {
        $rtp_relay = "replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";
    }
''' + marker)
Path('opensips.cfg').write_text(config)
PY
[[ $(getconf _NPROCESSORS_ONLN) -ge 8 ]]
"$runtime/bin/opensips" -C -f "$PWD/opensips.cfg" > parse.log 2>&1
"$runtime/bin/rtpengine" --config-file=none --table=-1 --foreground --log-stderr --log-level=4 \
    --interface="$sbc_ip" --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=23999 \
    --delete-delay=0 --offer-timeout=20 --silent-timeout=20 --timeout=20 > media.log 2>&1 &
media=$!
python3 "$runtime/lab/rtpengine_ng.py" --wait 45 ping > ng-ready.json
"$runtime/bin/opensips" -F -P "$PWD/opensips.pid" -f "$PWD/opensips.cfg" > sip.log 2>&1 &
sip=$!
for ((i=0; i<300; i++)); do
    kill -0 "$sip" "$media"
    if ss -H -lun 'sport = :5060' | grep -Fq " $sbc_ip:5060 "; then break; fi
    sleep .1
done
ss -H -lun 'sport = :5060' | grep -Fq " $sbc_ip:5060 "
python3 "$runtime/lab/rtpengine_ng.py" list > ng-before.json
touch sbc-ready
python3 -u "$bench/docker-mixed-sample.py" "$duration" "$sip" "$media" >> samples.jsonl &
sample=$!
finished=
status=0
wait -n -p finished "$sip" "$media" "$sample" || status=$?
if [[ ${finished:-} == "$sample" && $status == 0 && -f soak-result.json ]]; then
    exit 0
fi
case ${finished:-} in
    "$sip") child=opensips ;;
    "$media") child=rtpengine ;;
    "$sample") child=sampler ;;
    *) child=unknown ;;
esac
printf '{"child":"%s","exit_code":%d}\n' "$child" "$status" > child-exit.json
exit 1
