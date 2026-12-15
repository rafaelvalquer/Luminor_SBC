#!/usr/bin/env bash
# Disposable Debian container or Linux network namespace with no external interfaces.
set -euo pipefail
umask 077
[[ $# -le 2 && $EUID == 0 && $(ip -o link show | wc -l) == 1 ]]
if [[ ! -f /.dockerenv ]]; then
    [[ ${LUMINOR_LAB_NETNS:-0} == 1 && ! /proc/self/ns/net -ef /proc/1/ns/net ]]
fi
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip link show lo >/dev/null

repo=$(cd "$(dirname "$0")/.." && pwd)
proof=$(realpath -e -- "${1:-/proof}")
for artifact in call.pcap journal routing opensips.log rtpengine.log tcpdump.log wire.log profile.json; do
    [[ ! -e "$proof/$artifact" && ! -L "$proof/$artifact" ]]
done
candidate=
candidate_modules=(tm rtp_relay b2b_logic b2b_entities rtpengine)
if [[ $# == 2 ]]; then
    candidate=$(realpath -e -- "$2")
    for module in "${candidate_modules[@]}"; do
        [[ -f $candidate/$module.so && ! -L $candidate/$module.so ]]
    done
fi
root=$(mktemp -d /dev/shm/luminor-media-concurrent.XXXXXX)
moddir="$root/modules"
mkdir -m 0755 "$moddir"
for module in /usr/lib/x86_64-linux-gnu/opensips/modules/*.so; do ln -s "$module" "$moddir/"; done

export PYTHONDONTWRITEBYTECODE=1
sip= media= capture= writer=
addresses=()
cleanup() {
    if [[ -n $writer ]]; then kill -CONT "$writer" 2>/dev/null || true; fi
    if [[ -n $capture ]]; then kill -INT "$capture" 2>/dev/null || true; wait "$capture" || true; fi
    for pid in "$sip" "$media"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    for address in "${addresses[@]}"; do ip addr del "$address/32" dev lo || true; done
    rm -rf -- "$root"
}
trap cleanup EXIT

if [[ -n $candidate ]]; then
    for module in "${candidate_modules[@]}"; do
        ln -sfn "$candidate/$module.so" "$moddir/$module.so"
    done
fi

ip link set lo up
for address in 192.168.56.{10,11,20,30,31,32,33}; do
    ip addr add "$address/32" dev lo
    addresses+=("$address")
done

python3 "$repo/lab/check-p7-media-concurrent-fixture.py" --profile "$proof/profile.json"
binding=()
shutdown=${LUMINOR_MEDIA_TEST_SHUTDOWN:-0}
if [[ $shutdown == 1 ]]; then [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; fi
if [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; then
    binding=(--media-observations)
elif [[ ${LUMINOR_MEDIA_ATTEMPT_BINDING:-0} == 1 ]]; then
    binding=(--media-attempt-binding)
fi
LUMINOR_OBSERVABILITY_NODE=fixture-node LUMINOR_OBSERVABILITY_GENERATION="$(openssl rand -hex 16)" \
    LUMINOR_OBSERVABILITY_CDR_SOCKET="$root/evi.sock" LUMINOR_OBSERVABILITY_CDR_JOURNAL="$root/journal" \
    LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$root/routing" \
    python3 "$repo/engines/opensips/compile-trunks.py" "$proof/profile.json" --out "$root/sip.cfg" "${binding[@]}"
if (( ${#binding[@]} )); then
    sed -i -e '1i log_level=3' \
        -e '/^loadmodule "rtp_relay.so"$/a modparam("rtp_relay", "test_media_attempt_log", 1)' "$root/sip.cfg"
fi
if [[ $shutdown == 1 ]]; then
    sed -i "/^loadmodule \"tm.so\"$/a loadmodule \"mi_datagram.so\"\nmodparam(\"mi_datagram\", \"socket_name\", \"$root/server.sock\")\nmodparam(\"mi_datagram\", \"unix_socket_mode\", 0600)" "$root/sip.cfg"
fi
sed -i "1i mpath=\"$moddir/\"" "$root/sip.cfg"
chown opensips:opensips "$root" "$root/sip.cfg"
as_opensips=(setpriv --reuid=opensips --regid=opensips --clear-groups)
"${as_opensips[@]}" opensips -C -f "$root/sip.cfg"

rtpengine --config-file=none --foreground --log-stderr --table=-1 --interface=192.168.56.20 \
    --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 --delete-delay=0 >"$proof/rtpengine.log" 2>&1 &
media=$!
python3 "$repo/lab/rtpengine_ng.py" --wait 8 ping >/dev/null

tcpdump --immediate-mode -ni lo -U -w "$proof/call.pcap" \
    'udp port 5060 or udp port 2223 or udp portrange 20000-20199' >"$proof/tcpdump.log" 2>&1 &
capture=$!
for _ in {1..50}; do
    if grep -qs 'listening on' "$proof/tcpdump.log"; then break; fi
    kill -0 "$capture"
    sleep .1
done
grep -q 'listening on' "$proof/tcpdump.log"

"${as_opensips[@]}" opensips -F -f "$root/sip.cfg" >"$proof/opensips.log" 2>&1 &
sip=$!
for _ in {1..80}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
if [[ $shutdown == 1 ]]; then
    writer=$("${as_opensips[@]}" env PYTHONPATH="$repo/lab" python3 - "$root" <<'PY'
from pathlib import Path
import sys
from opensips_statistics import request_mi

pids = [process["PID"] for process in request_mi(Path(sys.argv[1]), "ps")["Processes"]
        if process["Type"] == "Luminor media writer"]
assert len(pids) == 1 and type(pids[0]) is int and pids[0] > 1
print(pids[0])
PY
)
    [[ $(awk '/^PPid:/ {print $2}' "/proc/$writer/status") == "$sip" ]]
    kill -STOP "$writer"
fi
python3 "$repo/lab/check-p7-media-concurrent-fixture.py" | tee "$proof/wire.log"
if [[ $shutdown == 1 ]]; then
    "${as_opensips[@]}" env PYTHONPATH="$repo/lab" python3 - "$root" >"$proof/shutdown-metrics.json" <<'PY'
import json
from pathlib import Path
import sys
from opensips_statistics import sample_statistics

expected = {f"rtp_relay:media_observations_{key}": 0 for key in
            ("queue_busy", "queue_full", "queue_closed", "evi_unavailable", "evi_error", "evi_ok")}
expected["rtp_relay:media_observations_enqueued"] = 4
sample = sample_statistics(Path(sys.argv[1]), expected.keys())
assert sample == expected, sample
print(json.dumps(sample, sort_keys=True))
PY
    [[ $(grep -c '^m1|' "$root/routing" || true) == 0 ]]
    kill -TERM "$sip"
    for _ in {1..100}; do
        if grep -q 'terminated, still waiting' "$proof/opensips.log"; then break; fi
        sleep .02
    done
    grep -q 'terminated, still waiting' "$proof/opensips.log"
    kill -CONT "$writer"
    writer=
    wait "$sip"
    sip=
    [[ $(grep -c '^m1|' "$root/routing") == 4 ]]
fi
if [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; then
    for _ in {1..30}; do
        if [[ $(grep -c '^m1|' "$root/routing") == 4 ]]; then break; fi
        sleep .1
    done
    grep '^m1|' "$root/routing" >"$proof/media.m1"
    [[ $(wc -l <"$proof/media.m1") == 4 ]]
fi
install -m 0600 "$root/journal" "$root/routing" "$proof/"
grep '^r1|' "$proof/routing" >"$proof/attempts.r1"
[[ $(wc -l <"$proof/journal") == 14 && $(wc -l <"$proof/attempts.r1") == 4 ]]
expected_rows=4
if [[ ${LUMINOR_MEDIA_OBSERVATIONS:-0} == 1 ]]; then expected_rows=8; fi
[[ $(wc -l <"$proof/routing") == "$expected_rows" ]]
kill -INT "$capture"
wait "$capture"
capture=
grep -Fx '0 packets dropped by kernel' "$proof/tcpdump.log"
