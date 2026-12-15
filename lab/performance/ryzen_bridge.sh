#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
[[ $# == 2 && $1 =~ ^[0-9]+$ && $2 =~ ^[0-9]+$ ]]
calls=$1 caps=$2
[[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv && $(ip -o link show | wc -l) -eq 1 ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
[[ -d /reservation ]]
exec 9>/reservation/bridge.lock
flock -n -E 75 9
export PATH=/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
mkdir -m 700 /evidence /tmp/luminor-25375d0-runtime
cd /evidence
tar -xf /bundle/scripts.tar
cp /runtime/opensips-example.cfg /tmp/luminor-25375d0-runtime/
cp -a /runtime/bin /runtime/modules /runtime/lib /tmp/luminor-25375d0-runtime/
for script in routed_sbc.sh routed_hold.sh; do tr -d '\015' < /bundle/"$script" > "$script"; done
cp lab/sipp/p0-uac.xml lab/sipp/p0-uas.xml .
python3 -B lab/performance/hold_plan.py node "$calls" "$caps" 60 2048 256 256 1024 > hold-plan.txt
read -r _ _ disk_min _ _ sbc_port_max _ < hold-plan.txt
disk=$(df -Pk . | awk 'NR==2 {print $4}')
(( disk >= disk_min ))
sha256sum /usr/bin/sipp /tmp/luminor-25375d0-runtime/bin/{opensips,rtpengine} /tmp/luminor-25375d0-runtime/opensips-example.cfg > inputs.sha256
uname -r > kernel.txt
cat /sys/fs/cgroup/cpuset.cpus.effective > cpuset.txt
for n in 16 18 20 22; do cat "/sys/devices/system/cpu/cpu$n/topology/thread_siblings_list"; done > siblings.txt
ip -br addr > network.before
ip addr add 192.168.56.10/32 dev lo
ip addr add 192.168.56.20/32 dev lo
ip addr add 192.168.56.30/32 dev lo
taskset -c 16,18 bash routed_sbc.sh routed hold userspace hostinger 320 "$sbc_port_max" > sbc.log 2>&1 &
sbc=$!
trap 'kill -TERM "$sbc" 2>/dev/null || true; wait "$sbc" || true' EXIT
for ((attempt=0; attempt<65; attempt++)); do
    if grep -Fxq 'READY SBC' sbc.log; then break; fi
    kill -0 "$sbc"
    sleep .1
done
grep -Fxq 'READY SBC' sbc.log
taskset -c 20,22 prlimit --nofile=1024:1024 -- bash routed_hold.sh "$calls" "$caps" 60 local-bridge 2048 256 256 1024 > bridge.json
python3 -B lab/rtpengine_ng.py list > ng-after.json
python3 - "$calls" "$caps" <<'PY'
import json
import sys
from pathlib import Path
proof = json.loads(Path("bridge.json").read_text())["hold"]
calls, caps = map(int, sys.argv[1:])
if not proof["capture_complete"] or not proof["rtp"] or not proof["rtp"]["valid"]:
    raise SystemExit("Captura ou RTP inválido")
if not proof["sip"] or proof["sip"]["min_established"] != calls or proof["sip"]["completed"] != calls:
    raise SystemExit("Patamar SIP incompleto")
if abs((proof["sip"]["caps_observed"] or 0)/caps - 1) > .01 or proof["uac_status"] or proof["uas_status"]:
    raise SystemExit("Carga ofertada ou SIPp divergiu")
metrics = proof["metrics"]
if not metrics or not metrics["rede"]["udp_delta"] or not metrics["processos"]["processos"]:
    raise SystemExit("Telemetria do patamar incompleta")
events = metrics["cgroup"]["memoria"]["delta_eventos"]
if events is None or any(events.get(name, 0) for name in ("oom", "oom_kill", "oom_group_kill")):
    raise SystemExit("Contadores OOM indisponíveis ou acima de zero")
if json.loads(Path("ng-after.json").read_text())["calls"]:
    raise SystemExit("Sessões NG residuais")
PY
kill -TERM "$sbc"
wait "$sbc"
trap - EXIT
if ss -H -lun | grep -Eq '192\.168\.56\.20:5060|127\.0\.0\.1:2223'; then
    echo "Socket SIP ou NG residual no namespace" >&2
    exit 1
fi
printf "PASS Ryzen Bridge PCMA %s/%s, 60s\n" "$calls" "$caps"
