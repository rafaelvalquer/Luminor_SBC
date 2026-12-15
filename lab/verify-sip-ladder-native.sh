#!/usr/bin/env bash
# Run in a disposable --network none container, with NET_ADMIN and NET_RAW.
set -euo pipefail
umask 077
[[ $# -le 1 && $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
repo=$(cd "$(dirname "$0")/.." && pwd)
root=$(mktemp -d /dev/shm/luminor-ladder.XXXXXX)
runtime=${1:-}
scenario=${LUMINOR_LADDER_SCENARIO:-failover}
case $scenario in failover|bye-481|absent|reinvite|disabled) ;; *) exit 2 ;; esac
if [[ ${LUMINOR_LADDER_PASSIVE:-0} == 1 ]]; then
    [[ $scenario != absent ]]
    ss -Hlun 'sport = :9060' | grep -q '127.0.0.1:9060'
fi
sip_bin=$(command -v opensips)
media_bin=$(command -v rtpengine)
moddir="$root/modules"
mkdir "$moddir"
chmod 0755 "$moddir"
for f in /usr/lib/x86_64-linux-gnu/opensips/modules/*.so; do ln -s "$f" "$moddir/"; done
if [[ -n $runtime ]]; then
    for f in "$runtime"/modules/*.so; do ln -sfn "$f" "$moddir/"; done
    sip_bin="$runtime/bin/opensips"
    media_bin="$runtime/bin/rtpengine"
    export LD_LIBRARY_PATH="$runtime/lib"
fi
export PYTHONDONTWRITEBYTECODE=1
sip= media=
addresses=()
cleanup() {
    for pid in "$sip" "$media"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    for ip in "${addresses[@]}"; do ip addr del "$ip/32" dev lo || true; done
    rm -rf -- "$root"
}
trap cleanup EXIT
ip link set lo up
for ip in 192.168.56.{10,20,30,31}; do
    ip addr add "$ip/32" dev lo
    addresses+=("$ip")
done
python3 "$repo/lab/check-sip-ladder-native.py" profile "$repo" "$root/profile.json" "$scenario"
evi_socket=$root/evi.sock
if [[ ${LUMINOR_LADDER_EXTERNAL_CDR:-0} == 1 ]]; then
    evi_socket=/run/luminor-ladder-e2e/evi.sock
    [[ -S $evi_socket ]]
fi
ladder=()
if [[ $scenario != disabled ]]; then ladder=(--sip-ladder-trunk pbx); fi
python3 "$repo/engines/opensips/compile-trunks.py" "$root/profile.json" --out "$root/sip.cfg" \
    --cdr-node fixture-node --cdr-generation "$(openssl rand -hex 16)" "${ladder[@]}" \
    --cdr-socket "$evi_socket" --cdr-journal "$root/journal"
sed -i "1i mpath=\"$moddir/\"" "$root/sip.cfg"
chown opensips:opensips "$root" "$root/sip.cfg"
as_opensips=(setpriv --reuid=opensips --regid=opensips --clear-groups)
"${as_opensips[@]}" "$sip_bin" -C -f "$root/sip.cfg"
"$media_bin" --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 >"$root/media.log" 2>&1 &
media=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 8 ping >/dev/null
"${as_opensips[@]}" "$sip_bin" -F -f "$root/sip.cfg" >"$root/sip.log" 2>&1 &
sip=$!
for _ in {1..80}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    if ! kill -0 "$sip"; then tail -n 15 "$root/sip.log"; exit 1; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
if ! python3 "$repo/lab/check-sip-ladder-native.py" capture "$repo" "$root/journal" "$scenario"; then
    tail -n 30 "$root/sip.log" >&2
    tail -n 30 "$root/media.log" >&2
    exit 1
fi
python3 "$repo/lab/rtpengine_ng.py" list | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
