#!/usr/bin/env bash
# Disposable Debian container with --network none, NET_ADMIN and NET_RAW.
set -euo pipefail
umask 077
[[ $# -le 1 && $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip link show lo >/dev/null

repo=$(cd "$(dirname "$0")/.." && pwd)
proof=$(realpath -e -- "${1:-/proof}")
for artifact in call.pcap journal routing opensips.log rtpengine.log tcpdump.log wire.log profile.json; do
    [[ ! -e "$proof/$artifact" && ! -L "$proof/$artifact" ]]
done
root=$(mktemp -d /dev/shm/luminor-media-concurrent.XXXXXX)
moddir="$root/modules"
mkdir -m 0755 "$moddir"
for module in /usr/lib/x86_64-linux-gnu/opensips/modules/*.so; do ln -s "$module" "$moddir/"; done

export PYTHONDONTWRITEBYTECODE=1
sip= media= capture=
addresses=()
cleanup() {
    if [[ -n $capture ]]; then kill -INT "$capture" 2>/dev/null || true; wait "$capture" || true; fi
    for pid in "$sip" "$media"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    for address in "${addresses[@]}"; do ip addr del "$address/32" dev lo || true; done
    rm -rf -- "$root"
}
trap cleanup EXIT

ip link set lo up
for address in 192.168.56.{10,11,20,30,31,32,33}; do
    ip addr add "$address/32" dev lo
    addresses+=("$address")
done

python3 "$repo/lab/check-p7-media-concurrent-fixture.py" --profile "$proof/profile.json"
binding=()
if [[ ${LUMINOR_MEDIA_ATTEMPT_BINDING:-0} == 1 ]]; then binding=(--media-attempt-binding); fi
LUMINOR_OBSERVABILITY_NODE=fixture-node LUMINOR_OBSERVABILITY_GENERATION="$(openssl rand -hex 16)" \
    LUMINOR_OBSERVABILITY_CDR_SOCKET="$root/evi.sock" LUMINOR_OBSERVABILITY_CDR_JOURNAL="$root/journal" \
    LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$root/routing" \
    python3 "$repo/engines/opensips/compile-trunks.py" "$proof/profile.json" --out "$root/sip.cfg" "${binding[@]}"
if (( ${#binding[@]} )); then
    sed -i -e '1i log_level=3' \
        -e '/^loadmodule "rtp_relay.so"$/a modparam("rtp_relay", "test_media_attempt_log", 1)' "$root/sip.cfg"
fi
sed -i "1i mpath=\"$moddir/\"" "$root/sip.cfg"
chown opensips:opensips "$root" "$root/sip.cfg"
as_opensips=(setpriv --reuid=opensips --regid=opensips --clear-groups)
"${as_opensips[@]}" opensips -C -f "$root/sip.cfg"

tcpdump --immediate-mode -ni lo -U -w "$proof/call.pcap" \
    'udp port 5060 or udp port 2223 or udp portrange 20000-20199' >"$proof/tcpdump.log" 2>&1 &
capture=$!
for _ in {1..50}; do
    if grep -q 'listening on' "$proof/tcpdump.log"; then break; fi
    kill -0 "$capture"
    sleep .1
done
grep -q 'listening on' "$proof/tcpdump.log"

rtpengine --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 >"$proof/rtpengine.log" 2>&1 &
media=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 8 ping >/dev/null
"${as_opensips[@]}" opensips -F -f "$root/sip.cfg" >"$proof/opensips.log" 2>&1 &
sip=$!
for _ in {1..80}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
python3 "$repo/lab/check-p7-media-concurrent-fixture.py" | tee "$proof/wire.log"
install -m 0600 "$root/journal" "$root/routing" "$proof/"
[[ $(wc -l <"$proof/journal") == 14 && $(wc -l <"$proof/routing") == 4 ]]
kill -INT "$capture"
wait "$capture"
capture=
grep -Fx '0 packets dropped by kernel' "$proof/tcpdump.log"
