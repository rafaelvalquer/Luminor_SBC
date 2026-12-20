#!/usr/bin/env bash
# A/B do failover PCMA com os binários do bundle, em um contêiner sem rede externa.
set -Eeuo pipefail
umask 077
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
[[ ( $# == 3 || $# == 4 ) && $EUID == 0 && -f /.dockerenv && $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
bundle=$(realpath -e -- "$1")
mode=$2
out=$(realpath -m -- "$3")
[[ $mode == default || $mode == zero ]]
scenario=${4:-failover}
[[ $scenario == failover || ( ( $scenario == identity || $scenario == retained-failover ) && $mode == default ) ]]
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
(cd "$bundle" && sha256sum --check --strict --quiet SHA256SUMS)
(cd "$bundle/packages" && sha256sum --check --strict --quiet SHA256SUMS)
mkdir -m 0700 "$out"
work=$(mktemp -d /var/tmp/luminor-failover-delay.XXXXXXXX)
sip= media= capture=
cleanup() {
    local status=$?
    trap - EXIT
    if [[ $capture ]]; then kill -INT "$capture" 2>/dev/null || true; wait "$capture" || true; fi
    for pid in "$sip" "$media"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    rm -rf -- "$work"
    printf '%s\n' "$status" >"$out/status"
    exit "$status"
}
trap cleanup EXIT
chmod 0755 "$work"
mkdir -m 0755 "$work/packages" "$work/modules"
for pattern in 'opensips_*.deb' 'opensips-auth-modules_*.deb' 'luminor-sbc-opensips-modules_*.deb' 'luminor-sbc-rtpengine_*.deb'; do
    packages=("$bundle/packages/"$pattern)
    [[ ${#packages[@]} == 1 && -f ${packages[0]} ]]
    dpkg-deb -x "${packages[0]}" "$work/packages"
    sha256sum "${packages[0]}" >>"$out/packages.sha256"
done
sip_bin=$work/packages/usr/sbin/opensips
media_bin=$work/packages/usr/lib/luminor/sbc/rtpengine/rtpengine
[[ -x $sip_bin && -x $media_bin ]]
for module in "$work/packages/usr/lib/x86_64-linux-gnu/opensips/modules/"*.so; do
    ln -s "$module" "$work/modules/"
done
for module in "$work/packages/usr/lib/luminor/sbc/opensips/modules/"*.so; do
    ln -sfn "$module" "$work/modules/$(basename "$module")"
done
ip link set lo up
for address in 192.168.56.{10,20,30,31}; do ip addr add "$address/32" dev lo; done
python3 -B "$repo/lab/check-sip-ladder-native.py" profile "$repo" "$out/profile.json" failover
python3 - "$out/profile.json" <<'PYTHON'
import json
from pathlib import Path
import sys
path = Path(sys.argv[1])
profile = json.loads(path.read_text())
profile['observability'] = dict(level='standard', routing_journal_format='r2', sip_ladder_trunks=['pbx'])
path.write_text(json.dumps(profile))
PYTHON
export LUMINOR_OBSERVABILITY_NODE=fixture-node
export LUMINOR_OBSERVABILITY_GENERATION=0123456789abcdef0123456789abcdef
export LUMINOR_OBSERVABILITY_CDR_SOCKET="$work/evi.sock"
export LUMINOR_OBSERVABILITY_CDR_JOURNAL="$work/cdr"
export LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="$work/routing"
identity=${LUMINOR_LAB_NG_CONTEXT_IDENTITY:-0}
[[ $identity == 0 || $identity == 1 ]]
compile_args=()
if [[ $identity == 1 ]]; then compile_args=(--ng-context-identity); fi
python3 -B "$repo/engines/opensips/compile-trunks.py" "$out/profile.json" --out "$work/sip.cfg" "${compile_args[@]}"
sed -i "1i mpath=\"$work/modules/\"" "$work/sip.cfg"
chown opensips:opensips "$work" "$work/sip.cfg"
as_sip=(setpriv --reuid opensips --regid opensips --clear-groups)
"${as_sip[@]}" "$sip_bin" -C -f "$work/sip.cfg" >"$out/sip-check.log" 2>&1
delay=()
if [[ $mode == zero ]]; then delay=(--delete-delay=0); fi
"$media_bin" --config-file=none --foreground --log-stderr --nftables-chain= --table=-1 \
    --interface=192.168.56.20 --listen-ng=127.0.0.1:2223 --port-min=20000 --port-max=20199 \
    "${delay[@]}" >"$out/media.log" 2>&1 &
media=$!
python3 -B "$repo/lab/rtpengine_ng.py" --wait 8 ping >"$out/ng-ping.json"
"${as_sip[@]}" "$sip_bin" -F -f "$work/sip.cfg" >"$out/sip.log" 2>&1 &
sip=$!
for _ in {1..100}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
tcpdump --immediate-mode -ni lo -U -w "$out/call.pcap" \
    'udp and (port 5060 or port 2223 or portrange 20000-22001)' >"$out/tcpdump.log" 2>&1 &
capture=$!
for _ in {1..100}; do
    if grep -Fq 'listening on' "$out/tcpdump.log"; then break; fi
    kill -0 "$capture"
    sleep .05
done
grep -Fq 'listening on' "$out/tcpdump.log"
status=0
if [[ $scenario == identity ]]; then
    timeout 100 python3 -E -B "$repo/lab/check-p7-ng-call-identity.py" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == retained-failover ]]; then
    LUMINOR_FAILOVER_MEDIA=1 LUMINOR_FAILOVER_TERMINAL_RETENTION=1 timeout 100 \
        python3 -E -B "$repo/lab/check-cdr-evi-failure.py" failover >"$out/endpoints.log" 2>&1 || status=$?
else
    LUMINOR_FAILOVER_MEDIA=1 timeout 60 python3 -E -B "$repo/lab/check-cdr-evi-failure.py" failover >"$out/endpoints.log" 2>&1 || status=$?
fi
python3 -B "$repo/lab/rtpengine_ng.py" list >"$out/ng-after.json"
kill -INT "$capture"
wait "$capture"
capture=
grep -Fxq '0 packets dropped by kernel' "$out/tcpdump.log"
sha256sum "$out/call.pcap" >"$out/call.sha256"
if [[ $status == 0 && $scenario != failover ]]; then
    python3 -B "$repo/lab/check-p7-ng-identity-wire.py" "$scenario" "$out/call.pcap" >"$out/wire.json"
fi
printf 'mode=%s scenario=%s call_status=%s\n' "$mode" "$scenario" "$status"
exit "$status"
