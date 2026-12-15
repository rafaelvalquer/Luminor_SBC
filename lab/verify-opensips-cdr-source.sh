#!/usr/bin/env bash
# Exercise a rendered OpenSIPS profile in the isolated CDR suite network.
set -euo pipefail
umask 077
[[ ( $# == 4 || $# == 5 ) && $EUID == 0 ]]
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" &&
   $(ip -o link show | wc -l) == 1 &&
   -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
config=$(realpath -e -- "$1")
group=$2
out=$(realpath -m -- "$3")
engine=$(realpath -e -- "$4")
scenario=${5:-success}
repo=$(cd "$(dirname "$0")/.." && pwd)
mkdir -m 0700 -- "$out"
for address in 192.168.56.10 192.168.56.20 192.168.56.30 192.168.56.31; do
    ip addr replace "$address/32" dev lo
done
opensips_user=$(id -u opensips)
opensips_gid=$(id -g opensips)
cdr_gid=$(getent group "$group" | cut -d: -f3)
[[ $cdr_gid =~ ^[0-9]+$ ]]
as_opensips() {
    setpriv --reuid="$opensips_user" --regid="$opensips_gid" --groups="$opensips_gid,$cdr_gid" -- "$@"
}
sip= media= capture=
cleanup() {
    local result=$?
    for pid in "$sip" "$media" "$capture"; do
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
    /usr/sbin/opensips -F -f "$config" > "$out/opensips.log" 2>&1 &
sip=$!
for _ in {1..40}; do
    if ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'; then break; fi
    if ! kill -0 "$sip"; then tail -n 30 "$out/opensips.log"; exit 1; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -Fq '192.168.56.20:5060'
case $scenario in
    routing-unmatched)
        ip addr replace "192.168.56.41/32" dev lo
        tcpdump --immediate-mode -ni lo -U -w "$out/call.pcap" 'udp port 5060' >"$out/tcpdump.log" 2>&1 &
        capture=$!
        sleep .2
        python3 -B "$repo/lab/check-routing-unmatched-sip.py" | tee "$out/sip-outcome.json"
        kill -INT "$capture"
        wait "$capture"
        capture=
        ;;
    routing-admission|routing-admission-first-slot|routing-admission-rate)
        tcpdump --immediate-mode -ni lo -U -w "$out/call.pcap" 'udp port 5060' >"$out/tcpdump.log" 2>&1 &
        capture=$!
        sleep .2
        admission_case=group
        if [[ $scenario != routing-admission ]]; then
            admission_case=${scenario#routing-admission-}
        fi
        python3 -B "$repo/lab/check-routing-admission-sip.py" "$admission_case" | tee "$out/sip-outcome.json"
        kill -INT "$capture"
        wait "$capture"
        capture=
        ;;
    no-200|failover|failover-exhausted|bye-481|timeout-direct|timeout-failover|timeout-exhausted|timeout-cancel|remote-408)
        tcpdump --immediate-mode -ni lo -U -w "$out/call.pcap" 'udp port 5060' >"$out/tcpdump.log" 2>&1 &
        capture=$!
        sleep .2
        PYTHONDONTWRITEBYTECODE=1 python3 "$repo/lab/check-cdr-evi-failure.py" "$scenario" | tee "$out/sip-outcome.json"
        kill -INT "$capture"
        wait "$capture"
        capture=
        ;;
    success|missing-socket|recover|rotate-recover)
        numbers=(7000)
        if [[ $scenario == success ]]; then numbers+=(7001); fi
        for number in "${numbers[@]}"; do
            bash "$repo/lab/sipp/verify-published-call.sh" "$out/call-$number" 192.168.56.20 "$number" 192.168.56.30
        done
        ;;
    *) exit 2 ;;
esac
for _ in {1..20}; do
    python3 -B "$repo/lab/rtpengine_ng.py" list >"$out/ng-final.json"
    if python3 -c 'import json,sys; sys.exit(bool(json.load(sys.stdin)["calls"]))' <"$out/ng-final.json"; then
        break
    fi
    sleep .1
done
if [[ $scenario != no-200 ]]; then
    python3 -c 'import json,sys; assert not json.load(sys.stdin)["calls"]' <"$out/ng-final.json"
fi
