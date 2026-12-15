#!/usr/bin/env bash
set -euo pipefail
umask 077
seconds=$1
cd -- "$2"
links=$(ip -o link show)
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ||
      $links != '1: lo: '* || $links == *$'\n'* ||
      -n $(ip -4 route show table all default) || -n $(ip -6 route show table all default) ]]; then
    printf 'generator requires a separate network namespace with loopback only\n' >&2
    exit 2
fi
ip link set lo up
for suffix in 10 11 20 30 31; do
    ip addr add "192.168.57.$suffix/32" dev lo
done
exec 3<&0
python3 -B lab/mixed-cdr-ssh-edge.py generator "$seconds" <&3 2> >(tee edge.log >&2) &
edge=$!
trap 'kill -TERM "$edge" 2>/dev/null || true; wait "$edge" || true' EXIT
for ((i=0; i<100; i++)); do
    if grep -qs '^READY generator$' edge.log; then break; fi
    kill -0 "$edge"
    sleep .1
done
grep -q '^READY generator$' edge.log
result=0
LUMINOR_MIXED_LINK=lo LUMINOR_MIXED_UDP_OBSERVE=1 \
    bash lab/run-mixed-cdr-generator.sh "$seconds" "$2/uas.g729" "$2/run" >&2 || result=$?
printf 'GENERATOR_EXIT %s\n' "$result" >&2
exit "$result"
