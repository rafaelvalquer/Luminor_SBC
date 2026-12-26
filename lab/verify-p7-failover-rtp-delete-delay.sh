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
fault=
late_args=()
ng_fault=
case "$scenario" in
    failover) ;;
    identity|retained-failover|remote-503|early-503|no-200|timeout-cancel|timeout-direct|admin-cancel|non-b2b|reinvite-503|reinvite-503-same|reinvite-bye|delay-global|delay-leg|delay-both-positive|delay-both-zero|delay-indexed-leg|delay-indexed-positive|delay-indexed-zero) [[ $mode == default ]] ;;
    reinvite-503-deferred|retained-failover-deferred) [[ $mode == default ]] ;;
    drop-ack|ok-warning) [[ $mode == default ]]; ng_fault=$scenario ;;
    fault-nonce|fault-top-context|fault-context|fault-bind-shm|fault-request-register|fault-reply-shm|fault-reply-register|fault-reply-shm-late|fault-reply-register-late|fault-peer-after-engage-late)
        [[ $mode == default ]]
        fault=${scenario#fault-}
        if [[ $fault == *-late ]]; then fault=${fault%-late}; late_args=(--without-sdp); fi
        ;;
    *) exit 2 ;;
esac
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
(cd "$bundle" && sha256sum --check --strict --quiet SHA256SUMS)
(cd "$bundle/packages" && sha256sum --check --strict --quiet SHA256SUMS)
mkdir -m 0700 "$out"
work=$(mktemp -d /var/tmp/luminor-failover-delay.XXXXXXXX)
sip= media= capture= proxy=
cleanup() {
    local status=$?
    trap - EXIT
    if [[ $capture ]]; then kill -INT "$capture" 2>/dev/null || true; wait "$capture" || true; fi
    for pid in "$sip" "$proxy" "$media"; do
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
sip_runtime=$work/packages/usr/lib/luminor/sbc/opensips
if [[ -e $sip_runtime/runtime-sha256.txt ]]; then
    (cd "$sip_runtime" && sha256sum --check --strict --quiet runtime-sha256.txt)
    sip_bin=$sip_runtime/opensips
fi
[[ -x $sip_bin && -x $media_bin ]]
for module in "$work/packages/usr/lib/x86_64-linux-gnu/opensips/modules/"*.so; do
    ln -s "$module" "$work/modules/"
done
for module in "$work/packages/usr/lib/luminor/sbc/opensips/modules/"*.so; do
    ln -sfn "$module" "$work/modules/$(basename "$module")"
done
if [[ $fault ]]; then
    instrumented=$(realpath -e -- "${LUMINOR_LAB_NG_IDENTITY_INSTRUMENTED:?use a lab-only build}")
    [[ $(cat "$instrumented/INSTRUMENTED") == ng-context-identity-faults ]]
    (cd "$instrumented/modules" && sha256sum --check --strict --quiet ../module-sha256.txt)
    for name in tm rtp_relay b2b_logic b2b_entities rtpengine; do
        [[ -f $instrumented/modules/$name.so && ! -L $instrumented/modules/$name.so ]]
        # A origem do build é privada (0700); copie para a fixture para que
        # o usuário de sinalização acesse os módulos sem mudar suas permissões.
        rm -- "$work/modules/$name.so"
        install -m 0644 "$instrumented/modules/$name.so" "$work/modules/$name.so"
    done
    cp "$instrumented/module-sha256.txt" "$out/instrumented-module-sha256.txt"
fi
ip link set lo up
for address in 192.168.56.{10,20,30,31}; do ip addr add "$address/32" dev lo; done
profile_scenario=failover
case "$scenario" in
    fault-top-context|remote-503|early-503|no-200|timeout-cancel|timeout-direct|admin-cancel|reinvite-503*|reinvite-bye|delay-*) profile_scenario=bye-481 ;;
esac
python3 -B "$repo/lab/check-sip-ladder-native.py" profile "$repo" "$out/profile.json" "$profile_scenario"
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
[[ ! $fault || $identity == 1 ]]
compile_args=()
if [[ $identity == 1 ]]; then compile_args=(--ng-context-identity); fi
python3 -B "$repo/engines/opensips/compile-trunks.py" "$out/profile.json" --out "$work/sip.cfg" "${compile_args[@]}"
media_options=()
codec_deferred=${LUMINOR_LAB_CODEC_DEFERRED:-0}
[[ $codec_deferred == 0 || $codec_deferred == 1 ]]
if [[ $codec_deferred == 1 || $scenario == reinvite-503-deferred || $scenario == retained-failover-deferred ]]; then
    sed -i '/^loadmodule "rtp_relay\.so"/a modparam("rtp_relay", "codec_transactions", 1)\nmodparam("rtp_relay", "codec_deferred_reoffers", 1)' "$work/sip.cfg"
    media_options+=(--codec-direction-limits=2,0,1,1)
fi
case "$scenario" in
    delay-global) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay_ctx(delete) = "delete-delay=7";' "$work/sip.cfg" ;;
    delay-leg) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay(delete) = "delete-delay=9";\n    $rtp_relay_peer(delete) = "delete-delay=9";' "$work/sip.cfg" ;;
    delay-both-positive) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay_ctx(delete) = "delete-delay=0";\n    $rtp_relay(delete) = "delete-delay=9";\n    $rtp_relay_peer(delete) = "delete-delay=9";' "$work/sip.cfg" ;;
    delay-both-zero) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay_ctx(delete) = "delete-delay=9";\n    $rtp_relay(delete) = "delete-delay=0";\n    $rtp_relay_peer(delete) = "delete-delay=0";' "$work/sip.cfg" ;;
    delay-indexed-leg) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $(rtp_relay(delete)[1]) = "delete-delay=9";' "$work/sip.cfg" ;;
    delay-indexed-positive) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay_ctx(delete) = "delete-delay=0";\n    $(rtp_relay(delete)[1]) = "delete-delay=9";' "$work/sip.cfg" ;;
    delay-indexed-zero) sed -i '/^    if (!rtp_relay_engage("rtpengine"))/i\    $rtp_relay_ctx(delete) = "delete-delay=9";\n    $(rtp_relay(delete)[1]) = "delete-delay=0";' "$work/sip.cfg" ;;
esac
if [[ $ng_fault ]]; then
    sed -i '/^loadmodule "rtpengine.so"/a modparam("rtpengine", "rtpengine_retr", 2)' "$work/sip.cfg"
fi
if [[ $scenario == timeout-direct ]]; then
    sed -i '/^loadmodule "tm.so"/a modparam("tm", "fr_timeout", 2)' "$work/sip.cfg"
fi
if [[ $fault || $scenario == non-b2b || $scenario == admin-cancel ]]; then
    # Use the same private MI transport as other functional fixtures. The
    # shorter lab timeout makes a tuple without a lifetime observable quickly.
    sed -i "/^loadmodule \"tm.so\"$/a loadmodule \"mi_datagram.so\"\nmodparam(\"mi_datagram\", \"socket_name\", \"$work/server.sock\")\nmodparam(\"mi_datagram\", \"unix_socket_mode\", 0600)" "$work/sip.cfg"
fi
if [[ $fault ]]; then
    sed -i '/^modparam("b2b_logic", "db_mode", 0)$/a modparam("b2b_logic", "cleanup_period", 1)\nmodparam("b2b_logic", "b2bl_th_init_timeout", 2)' "$work/sip.cfg"
fi
sed -i "1i mpath=\"$work/modules/\"" "$work/sip.cfg"
chown opensips:opensips "$work" "$work/sip.cfg"
as_sip=(setpriv --reuid opensips --regid opensips --clear-groups)
"${as_sip[@]}" "$sip_bin" -C -f "$work/sip.cfg" >"$out/sip-check.log" 2>&1
delay=()
if [[ $mode == zero ]]; then delay=(--delete-delay=0); fi
ng_port=2223
if [[ $ng_fault ]]; then ng_port=2224; fi
"$media_bin" --config-file=none --foreground --log-stderr --nftables-chain= --table=-1 \
    --interface=192.168.56.20 --listen-ng=127.0.0.1:"$ng_port" --port-min=20000 --port-max=20199 \
    "${delay[@]}" "${media_options[@]}" >"$out/media.log" 2>&1 &
media=$!
if [[ $ng_fault ]]; then
    python3 -B "$repo/lab/check-p7-ng-cleanup-proxy.py" "$ng_fault" >"$out/proxy.log" 2>&1 &
    proxy=$!
    for _ in {1..100}; do
        if grep -Fxq ready "$out/proxy.log"; then break; fi
        kill -0 "$proxy"
        sleep .05
    done
    grep -Fxq ready "$out/proxy.log"
fi
python3 -B "$repo/lab/rtpengine_ng.py" --wait 8 ping >"$out/ng-ping.json"
LUMINOR_LAB_NG_IDENTITY_FAULT="$fault" "${as_sip[@]}" "$sip_bin" -F -f "$work/sip.cfg" >"$out/sip.log" 2>&1 &
sip=$!
for _ in {1..100}; do
    if ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q '192.168.56.20:5060'
tcpdump --immediate-mode -ni lo -U -w "$out/call.pcap" \
    'udp and (port 5060 or port 2223 or port 2224 or portrange 20000-22001)' >"$out/tcpdump.log" 2>&1 &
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
elif [[ $scenario == reinvite-503* ]]; then
    proposed=sendonly
    if [[ $scenario == reinvite-503-same ]]; then proposed=sendrecv; fi
    timeout 100 python3 -E -B "$repo/lab/check-p7-ng-reinvite-reject.py" "$proposed" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == reinvite-bye ]]; then
    timeout 100 python3 -E -B "$repo/lab/check-p7-ng-overlap-bye.py" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == retained-failover || $scenario == retained-failover-deferred ]]; then
    LUMINOR_FAILOVER_MEDIA=1 LUMINOR_FAILOVER_TERMINAL_RETENTION=1 timeout 100 \
        python3 -E -B "$repo/lab/check-cdr-evi-failure.py" failover >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == non-b2b ]]; then
    "${as_sip[@]}" python3 -B "$repo/lab/check-p2-ng-non-b2b.py" "$work" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == admin-cancel ]]; then
    "${as_sip[@]}" python3 -B "$repo/lab/check-cdr-evi-failure.py" admin-cancel "$work" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == delay-* || $ng_fault ]]; then
    endpoint_scenario=remote-503
    if [[ $ng_fault ]]; then endpoint_scenario=cleanup-inconclusive; fi
    timeout 60 python3 -E -B "$repo/lab/check-cdr-evi-failure.py" "$endpoint_scenario" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $scenario == remote-503 || $scenario == early-503 || $scenario == no-200 || $scenario == timeout-cancel || $scenario == timeout-direct ]]; then
    timeout 60 python3 -E -B "$repo/lab/check-cdr-evi-failure.py" "$scenario" >"$out/endpoints.log" 2>&1 || status=$?
elif [[ $fault ]]; then
    python3 -B "$repo/lab/check-p2-ng-identity-fault.py" send --result "$out/result.json" \
        "${late_args[@]}" >"$out/endpoints.log" 2>&1 || status=$?
else
    LUMINOR_FAILOVER_MEDIA=1 timeout 60 python3 -E -B "$repo/lab/check-cdr-evi-failure.py" failover >"$out/endpoints.log" 2>&1 || status=$?
fi
python3 -B "$repo/lab/rtpengine_ng.py" list >"$out/ng-after.json"
kill -INT "$capture"
wait "$capture"
capture=
grep -Fxq '0 packets dropped by kernel' "$out/tcpdump.log"
sha256sum "$out/call.pcap" >"$out/call.sha256"
if [[ $status == 0 && $fault ]]; then
    python3 -B "$repo/lab/check-p2-ng-identity-fault.py" verify --result "$out/result.json" \
        --pcap "$out/call.pcap" --capture-log "$out/tcpdump.log" --opensips-log "$out/sip.log" \
        --point "$fault" >"$out/wire.json"
    "${as_sip[@]}" python3 -B - "$repo/lab" "$work" <<'PYTHON' >"$out/tuples.json"
import json
from pathlib import Path
import sys
import time
sys.path.insert(0, sys.argv[1])
from opensips_statistics import request_mi

deadline = time.monotonic() + 10
while True:
    result = request_mi(Path(sys.argv[2]), 'b2b_list')
    assert isinstance(result['Tuples'], list)
    if not result['Tuples']:
        break
    assert time.monotonic() < deadline, 'tuple survived the laboratory cleanup period'
    time.sleep(.1)
print(json.dumps({'remaining_b2b_tuples': 0}))
PYTHON
elif [[ $status == 0 && $scenario != failover ]]; then
    python3 -B "$repo/lab/check-p7-ng-identity-wire.py" "$scenario" "$out/call.pcap" >"$out/wire.json"
fi
printf 'mode=%s scenario=%s call_status=%s\n' "$mode" "$scenario" "$status"
exit "$status"
