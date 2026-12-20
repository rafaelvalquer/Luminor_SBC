#!/bin/bash
# Execute este worker em uma unidade transitÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â³ria sob a trava da Lightsail.
set -euo pipefail
umask 077
[[ ${INVOCATION_ID:-} && $EUID == 0 && ( $# == 1 || $# == 2 ) ]]
self=$(realpath -e -- "$0")
[[ "$1" =~ ^/home/[a-z_][a-z0-9_-]*/luminor-lab/contact-center\.[A-Za-z0-9]{8}$ ]]
[[ $(realpath -e -- "$1") == "$1" && -d "$1" && $(stat -c '%a' "$1") == 700 ]]
case "${LUMINOR_CONTACT_CENTER_PERIODO_MS:-}" in
    "") probe_options=(--rodadas 3) ;;
    380) probe_options=(--rodadas 27 --periodo-ms 380) ;;
    385) probe_options=(--rodadas 26 --periodo-ms 385) ;;
    390) probe_options=(--rodadas 26 --periodo-ms 390) ;;
    400) probe_options=(--rodadas 25 --periodo-ms 400) ;;
    450) probe_options=(--rodadas 23 --periodo-ms 450) ;;
    475) probe_options=(--rodadas 22 --periodo-ms 475) ;;
    500) probe_options=(--rodadas 20 --periodo-ms 500) ;;
    750) probe_options=(--rodadas 14 --periodo-ms 750) ;;
    *) echo "PerÃ­odo Contact Center fora da matriz" >&2; exit 2 ;;
esac
cd -- "$1"
if [[ "$#" == 1 ]]; then
    test "$(df -Pk . | awk 'NR==2{print $4}')" -ge 1081344
    test "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 163840
    snapshot() {
        ip -br address | sort || return 1
        ip -4 route show default || return 1
        ip -6 route show default | sed -E 's/ expires [0-9]+sec//g' || return 1
        ss -H -lntu | awk '{print $1,$5}' | sort || return 1
        nft -s -j list ruleset | sha256sum || return 1
        systemctl is-active luminor-sbc-alpha.target
    }
    finish() {
        local status=$?
        trap - EXIT
        snapshot > host.after || status=1
        cmp host.before host.after || status=1
        printf '%s\n' "$status" > exit-status
        exit "$status"
    }
    snapshot > host.before
    trap finish EXIT
    trap 'exit 124' INT TERM HUP
    unshare --net /bin/bash "$self" "$PWD" namespace
    exit
fi
[[ "$2" == namespace && $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
mapfile -t manifest < runtime.index
[[ ${#manifest[@]} == 4 ]]
runtime=${manifest[0]}
[[ $runtime =~ ^/var/tmp/luminor-candidate-9ce3c17\.[A-Za-z0-9]+/runtime\.[A-Za-z0-9]+$ ]]
[[ $(realpath -e -- "$runtime") == "$runtime" ]]
names=(bin/opensips bin/rtpengine opensips-example.cfg)
for n in "${!names[@]}"; do
    item=${manifest[n+1]}
    [[ ${item:0:64} =~ ^[0-9a-f]{64}$ && ${item:64} == "  ${names[n]}" ]]
done
(cd "$runtime"; printf '%s\n' "${manifest[@]:1}" | sha256sum -c --strict -) > runtime-verification.log
engine_env=(env "LD_LIBRARY_PATH=$runtime/lib:$runtime/modules")
sip="$runtime/bin/opensips"
media="$runtime/bin/rtpengine"
ip link set lo up
for last in 10 11 12 13 20 30 31 32 33 34; do ip addr add "192.168.56.$last/32" dev lo; done
readlink /proc/self/ns/net > namespace.txt
ip -br addr > addresses.txt
python3 -B lab/performance/contact_center_probe.py --perfil profile.json
python3 -B engines/opensips/compile-trunks.py profile.json --out compiled.cfg
{ printf 'mpath="%s/modules/"\n' "$runtime"; cat compiled.cfg; } > sip.cfg
"${engine_env[@]}" "$sip" -C -f "$PWD/sip.cfg" > parser.log 2>&1
cap_pid= sip_pid= media_pid=
cleanup() {
    if [[ $cap_pid ]]; then kill -INT "$cap_pid" 2>/dev/null || true; wait "$cap_pid" || true; fi
    for child in "$sip_pid" "$media_pid"; do
        if [[ $child ]]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi
    done
}
trap cleanup EXIT
trap 'exit 124' INT TERM HUP
taskset -c 0 "${engine_env[@]}" "$media" --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
   --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 > rtpengine.log 2>&1 &
media_pid=$!
python3 -B lab/rtpengine_ng.py --wait 8 ping > ng-ping.json
taskset -c 1 tcpdump --immediate-mode -U -n -i lo -w call.pcap udp > capture.log 2>&1 &
cap_pid=$!
for _ in {1..50}; do
    kill -0 "$cap_pid"
    if grep -qs listening capture.log; then break; fi
    sleep .1
done
grep -qs listening capture.log
taskset -c 0 "${engine_env[@]}" "$sip" -F -P "$PWD/opensips.pid" -f "$PWD/sip.cfg" > opensips.log 2>&1 &
sip_pid=$!
for _ in {1..70}; do
    kill -0 "$sip_pid"
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
taskset -c 1 python3 -B lab/performance/contact_center_probe.py "${probe_options[@]}" > contact-center.json 2> probe.log
python3 -B lab/rtpengine_ng.py list > ng-after.json
kill -INT "$cap_pid"
wait "$cap_pid"
cap_pid=
grep -qx '0 packets dropped by kernel' capture.log
grep -Eq '^[1-9][0-9]* packets captured$' capture.log
python3 -B -c '
import json
from pathlib import Path
ng = json.loads(Path("ng-after.json").read_bytes())
if ng.get("result") != "ok" or ng.get("calls") != [] or ng.get("limit_reached"):
    raise SystemExit("SessÃƒÂµes NG residuais no Contact Center")
'
sha256sum call.pcap capture.log contact-center.json ng-after.json profile.json sip.cfg > proof.sha256
