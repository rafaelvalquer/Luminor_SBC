#!/usr/bin/env bash
# Exercise a rendered OpenSIPS profile in the isolated CDR suite network.
set -euo pipefail
umask 077
[[ $# == 4 && $EUID == 0 ]]
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" &&
   $(ip -o link show | wc -l) == 1 &&
   -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
config=$(realpath -e -- "$1")
group=$2
out=$(realpath -m -- "$3")
engine=$(realpath -e -- "$4")
repo=$(cd "$(dirname "$0")/.." && pwd)
mkdir -m 0700 -- "$out"
for address in 192.168.56.10 192.168.56.20 192.168.56.30; do
    ip addr add "$address/32" dev lo
done
opensips_user=$(id -u opensips)
opensips_gid=$(id -g opensips)
cdr_gid=$(getent group "$group" | cut -d: -f3)
[[ $cdr_gid =~ ^[0-9]+$ ]]
as_opensips() {
    setpriv --reuid="$opensips_user" --regid="$opensips_gid" --groups="$opensips_gid,$cdr_gid" -- "$@"
}
sip= media=
cleanup() {
    local result=$?
    for pid in "$sip" "$media"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    exit "$result"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
as_opensips /usr/sbin/opensips -C -f "$config" > "$out/opensips-check.log" 2>&1 || {
    tail -n 20 "$out/opensips-check.log"
    exit 1
}
"$engine" --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 > "$out/rtpengine.log" 2>&1 &
media=$!
python3 -B "$repo/lab/rtpengine_ng.py" --wait 5 ping >/dev/null
setpriv --reuid="$opensips_user" --regid="$opensips_gid" --groups="$opensips_gid,$cdr_gid" -- \
    /usr/sbin/opensips -F -E -f "$config" > "$out/opensips.log" 2>&1 &
sip=$!
for _ in {1..40}; do
    if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    if ! kill -0 "$sip"; then tail -n 30 "$out/opensips.log"; exit 1; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'
for number in 7000 7001; do
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/call-$number" 192.168.56.20 "$number" 192.168.56.30
done
python3 -B "$repo/lab/rtpengine_ng.py" list | python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]'
