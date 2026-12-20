#!/usr/bin/env bash
# Run a functional call without attaching the lab to a host network interface.
set -euo pipefail

mode=${1:?use pcma or g729}
out=${2:?use a new evidence directory}
[[ $mode == pcma || $mode == g729 ]] || exit 2
collect_baseline=${LUMINOR_LAB_COLLECT_BASELINE:-1}
[[ $collect_baseline == 0 || $collect_baseline == 1 ]] || exit 2
number=${LUMINOR_LAB_P1_NUMBER:-7000}
uas_ip=192.168.56.30
transport=${LUMINOR_LAB_P1_TRANSPORT:-udp}
dtmf=${LUMINOR_LAB_P2_DTMF:-}
strict_payloads=${LUMINOR_LAB_P2_STRICT_PAYLOADS:-0}
withdraw_event=${LUMINOR_LAB_P2_WITHDRAW_EVENT:-0}
test_kernel=${LUMINOR_LAB_TEST_KERNEL:-0}
candidate=${LUMINOR_LAB_RTPENGINE_BINARY:-}
strict_unsupported=${LUMINOR_LAB_P2_STRICT_UNSUPPORTED:-0}
[[ $strict_payloads == 0 ||
    ( $strict_payloads == 1 && ( $dtmf == keep || $dtmf == probe-strip ) ) ]] || exit 2
[[ $strict_unsupported == 0 ||
    ( $strict_unsupported == 1 && $strict_payloads == 1 && $dtmf == probe-strip && -z $candidate ) ]] || exit 2
mixed_info_leg=
mixed_failover=${LUMINOR_LAB_P2_DTMF_FAILOVER:-0}
reinvite_from=${LUMINOR_LAB_P2_DTMF_REINVITE_FROM:-}
case "$dtmf" in
    mixed-caller) mixed_info_leg=caller ;;
    mixed-callee) mixed_info_leg=callee ;;
esac
[[ $mixed_failover == 0 || ( $mixed_failover == 1 && -n $mixed_info_leg ) ]] || exit 2
reinvite=()
if [[ -n $reinvite_from ]]; then
    [[ ( -n $mixed_info_leg || $withdraw_event == 1 ) &&
        ( $reinvite_from == caller || $reinvite_from == callee ) ]] || exit 2
    reinvite=(--reinvite-from "$reinvite_from")
fi
dtmf_notify=${LUMINOR_LAB_P2_DTMF_NOTIFY:-0}
[[ $dtmf_notify == 0 || ( $dtmf_notify == 1 && $dtmf == keep ) ]] || exit 2
sip_info=${LUMINOR_LAB_P2_SIP_INFO:-0}
[[ $withdraw_event == 0 ||
    ( $withdraw_event == 1 && $dtmf == keep && $dtmf_notify == 0 && $sip_info == 0 ) ]] || exit 2
[[ $test_kernel == 0 ||
    ( $test_kernel == 1 && $mode == pcma && $strict_payloads == 1 && $strict_unsupported == 0 ) ]] || exit 2
if [[ $sip_info != 0 ]]; then
    [[ $mode == pcma && ( $sip_info == 1 || $sip_info == convert || $sip_info == unnegotiated ) ]] || exit 2
fi
if [[ $sip_info == convert || $sip_info == unnegotiated ]]; then
    [[ -n ${LUMINOR_LAB_P1_NUMBER:-} && -z $dtmf ]] || exit 2
fi
limits=()
p2_limits=${LUMINOR_LAB_P2_LIMITS:-0}
p2_codec_quota=${LUMINOR_LAB_P2_CODEC_QUOTA:-0}
[[ $p2_codec_quota == 0 ||
    ( $p2_codec_quota == 1 && $mode == g729 && $p2_limits == 0 && -n $candidate ) ||
    ( $p2_codec_quota == zero && $mode == pcma && $p2_limits == 0 && -n $candidate ) ]] || exit 2
p2_caps=${LUMINOR_LAB_P2_CAPS:-0}
p2_global_caps=${LUMINOR_LAB_P2_GLOBAL_CAPS:-0}
p2_route_caps=${LUMINOR_LAB_P2_ROUTE_GROUP_CAPS:-0}
p2_route_sessions=${LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS:-0}
p2_direction=${LUMINOR_LAB_P2_DIRECTION:-0}
p2_route_check=0
if [[ $p2_route_caps == 1 ]]; then p2_route_check=caps; fi
if [[ $p2_route_sessions == 1 ]]; then
    [[ $p2_route_caps == 0 ]] || exit 2
    p2_route_check=sessions
fi
[[ $p2_route_caps == 0 || $p2_route_caps == 1 ]] || exit 2
[[ $p2_route_sessions == 0 || $p2_route_sessions == 1 ]] || exit 2
[[ $p2_direction == 0 || $p2_direction == caps || $p2_direction == sessions ]] || exit 2
if [[ $p2_direction != 0 ]]; then
    [[ $p2_route_check == 0 ]] || exit 2
    p2_route_check="direction-$p2_direction"
fi
p2_sessions=${LUMINOR_LAB_P2_TRUNK_SESSIONS:-0}
p2_group_slots=${LUMINOR_LAB_P2_IP_GROUP_SLOTS:-0}
if [[ $p2_global_caps != 0 ]]; then
    [[ ( $p2_global_caps == 1 || $p2_global_caps == mixed ) && $mode == pcma && $transport == udp &&
        -n ${LUMINOR_LAB_P1_NUMBER:-} && -z $dtmf && $sip_info == 0 &&
        $p2_caps == 0 && $p2_sessions == 0 && $p2_limits == 0 && $p2_route_check == 0 ]] || exit 2
fi
if [[ $p2_route_check != 0 ]]; then
    [[ $mode == pcma && $transport == udp && -n ${LUMINOR_LAB_P1_NUMBER:-} &&
        -z $dtmf && $sip_info == 0 && $p2_caps == 0 && $p2_sessions == 0 && $p2_limits == 0 ]] || exit 2
fi
[[ $p2_group_slots == 0 || ( ( $p2_group_slots == 1 || $p2_group_slots == 2 ) &&
        ( $p2_sessions == 1 || $p2_sessions == early-cancel ) && $p2_limits == 0 ) ]] || exit 2
p2_session_timeout=0
p2_early_cancel=0
if [[ $p2_sessions == timeout ]]; then
    [[ $p2_limits == 0 ]] || exit 2
    p2_sessions=1
    p2_session_timeout=1
fi
if [[ $p2_sessions == early-cancel ]]; then
    [[ $p2_limits == 0 ]] || exit 2
    p2_sessions=1
    p2_early_cancel=1
fi
if [[ $p2_sessions == 1 ]]; then
    [[ $mode == pcma && $transport == udp && -n ${LUMINOR_LAB_P1_NUMBER:-} && -z $dtmf &&
        $sip_info == 0 && $p2_caps == 0 && ( $p2_limits == 0 || $p2_limits == cancel ) ]] || exit 2
fi
if [[ $p2_caps == 1 ]]; then
    [[ $mode == pcma && $transport == udp && -n ${LUMINOR_LAB_P1_NUMBER:-} && -z $dtmf &&
        $sip_info == 0 && $p2_limits == 0 ]] || exit 2
elif [[ $p2_limits == cancel ]]; then
    [[ $mode == pcma && $transport == udp && -n ${LUMINOR_LAB_P1_NUMBER:-} && -z $dtmf && $sip_info == 0 ]] || exit 2
    limits=(--max-media-sessions 1 --rtp-timeout 60 --silent-timeout 60 --offer-timeout 60)
elif [[ $p2_limits == 1 ]]; then
    [[ $mode == pcma && $transport == udp ]] || exit 2
    limits=(--max-media-sessions 1 --rtp-timeout 8 --silent-timeout 8 --offer-timeout 4)
fi
if [[ -n $dtmf ]]; then
    [[ $mode == pcma && -n ${LUMINOR_LAB_P1_NUMBER:-} &&
        ( ( $transport == udp && ( $dtmf == keep || $dtmf == strip || $dtmf == probe-strip ) ) ||
          ( $transport == tcp && $strict_payloads == 1 ) ||
          ( ( $dtmf == to-info || -n $mixed_info_leg ) && $sip_info == 0 ) ) ]] || exit 2
fi
sipp_transport=()
uac_retransmission=()
listener_flag=-lun
capture_filter=udp
if [[ $transport == tcp && -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    sipp_transport=(-t t1)
    listener_flag=-ltn
    capture_filter='udp or tcp port 5060'
elif [[ $transport != udp ]]; then
    exit 2
fi
if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    [[ $mode == pcma && ( $number == 7000 || $number == 7001 ) ]] || exit 2
    if [[ $number == 7001 ]]; then uas_ip=192.168.56.31; fi
fi
out=$(realpath -m -- "$out")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
if [[ ${3:-} != --inside ]]; then
    if [[ -n $candidate ]]; then
        exec unshare --net --mount --propagation private -- "$BASH" "$0" "$mode" "$out" --inside
    fi
    exec unshare --net -- "$BASH" "$0" "$mode" "$out" --inside
fi
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]] ||
   [[ $(ip -o link show | wc -l) != 1 ]]; then
    echo 'Lab requires a new namespace containing only loopback' >&2
    exit 1
fi
cd -- "$repo"
mkdir -m 0700 -- "$out"
if [[ -n $candidate ]]; then
    source lab/bind-rtpengine-candidate.sh
    bind_rtpengine_candidate "$candidate" "$out"
fi
for address in 192.168.56.10 192.168.56.20 "$uas_ip" 192.168.56.40; do
    ip address add "$address/32" dev lo
done
if [[ $mixed_failover == 1 ]]; then ip address add 192.168.56.32/32 dev lo; fi
if [[ $p2_caps == 1 || $p2_global_caps != 0 || $p2_route_check != 0 || $p2_sessions == 1 || $p2_codec_quota == 1 ]] ||
   { ((${#limits[@]})) && [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; }; then
    ip address add 192.168.56.41/32 dev lo
fi
if [[ $p2_route_check != 0 ]]; then
    other_ip=192.168.56.31
    if [[ $number == 7001 ]]; then other_ip=192.168.56.30; fi
    ip address add "$other_ip/32" dev lo
fi
if [[ $p2_group_slots != 0 || $p2_route_sessions == 1 || $p2_direction == sessions ]]; then
    ip address add 192.168.56.43/32 dev lo
fi
ip link set lo up
ip -brief address > "$out/interfaces.txt"
ip route show default > "$out/default-route.txt"
[[ ! -s "$out/default-route.txt" ]]
if [[ ${LUMINOR_LAB_TEST_FIREWALL:-} == 1 ]]; then
    ip address add 192.168.56.42/32 dev lo
    python3 infrastructure/nftables/render-firewall.py --bind 192.168.56.20 \
        --sip-peer 192.168.56.10/32 --sip-peer "$uas_ip/32" --sip-peer 192.168.56.40/32 \
        --media-peer 192.168.56.10/32 --media-peer "$uas_ip/32" \
        --media-ports 20000-20199 --out "$out/firewall.nft"
    nft add table inet luminor_lab_sentinel
    nft --check --file "$out/firewall.nft"
    nft --file "$out/firewall.nft"
    nft --file "$out/firewall.nft"
    nft list table inet luminor_lab_sentinel > "$out/firewall-sentinel.txt"
    python3 - <<'PY'
import socket

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
    client.bind(('192.168.56.42', 0))
    for port in (5060, 20000):
        client.sendto(b'Luminor firewall lab probe', ('192.168.56.20', port))
PY
    nft -j list table inet luminor_sbc > "$out/firewall-denied.json"
    python3 - "$out/firewall-denied.json" <<'PY'
import json
from pathlib import Path
import sys

entries = json.loads(Path(sys.argv[1]).read_text())['nftables']
counts = [expr['counter']['packets'] for entry in entries for expr in entry.get('rule', {}).get('expr', [])
          if 'counter' in expr]
if counts != [1, 0, 1, 0]:
    raise SystemExit(f'Unexpected firewall counters: {counts}')
print('PASS: unauthorized SIP and RTP dropped; other table preserved')
PY
fi
module_dir=${LUMINOR_LAB_MODULE_DIR:-}
if [[ -z $module_dir ]]; then
    module=$(find /usr/lib -name b2b_logic.so -print -quit)
    [[ -n $module ]]
    module_dir=${module%/*}
fi
media_options=("${limits[@]}")
if [[ $p2_session_timeout == 1 ]]; then
    media_options+=(--rtp-timeout 60 --silent-timeout 60 --offer-timeout 60)
fi
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas "$uas_ip" \
    --media "$mode" --out "$out/config" "${media_options[@]}"
if [[ $dtmf_notify == 1 ]]; then
    echo 'dtmf-log-dest = 127.0.0.1:41999' >> "$out/config/rtpengine.conf"
fi
if [[ $p2_codec_quota == 1 ]]; then
    printf '\nmax-codec-transcoding-sessions = 1\ntimeout = 8\nsilent-timeout = 8\noffer-timeout = 4\n' >> "$out/config/rtpengine.conf"
    sed -i 's/if ($si != "192.168.56.10") {/if ($si != "192.168.56.10" \&\& $si != "192.168.56.41") {/' "$out/config/opensips.cfg"
elif [[ $p2_codec_quota == zero ]]; then
    printf '\nmax-codec-transcoding-sessions = 0\n' >> "$out/config/rtpengine.conf"
fi
cp lab/sipp/p0-*.xml "$out/"
if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    python3 - "$transport" "$out/profile.json" "$dtmf" "$p2_limits" "$sip_info" "$strict_payloads" \
        "$p2_caps" "$p2_sessions" "$p2_group_slots" "$p2_global_caps" "$p2_route_check" "$number" "$mixed_failover" <<'PY'
import json
from pathlib import Path
import sys

profile = json.loads(Path('engines/opensips/templates/p1-trunks.example.json').read_text())
for trunk in profile['trunks']:
    trunk['transport'] = sys.argv[1]
if sys.argv[3] in ('mixed-caller', 'mixed-callee'):
    profile['media_profiles'] = {'g711': {'caller': 'rtp', 'callee': 'rtp',
        'allowed_codecs': ['PCMA'], 'dtmf_info_leg': sys.argv[3].split('-')[1]}}
    for route in profile['routes']:
        route['media_profile'] = 'g711'
    if sys.argv[13] == '1':
        route = next(route for route in profile['routes'] if route['number'] == sys.argv[12])
        final = route.pop('outbound')
        profile['trunks'].append({'id': 'unavailable', 'direction': 'outbound',
                                  'address': '192.168.56.32', 'port': 5060, 'transport': sys.argv[1]})
        profile['route_groups'] = {'dtmf_retry': {'strategy': 'priority', 'currency': 'BRL', 'members': [
            {'trunk': 'unavailable', 'priority': 1, 'cost_micros_per_minute': 10},
            {'trunk': final, 'priority': 2, 'cost_micros_per_minute': 10},
        ], 'failover': {'retries': 1, 'responses': [503]}}}
        route['route_group'] = 'dtmf_retry'
elif sys.argv[3]:
    profile['media_profiles'] = {'g711': {'caller': 'rtp', 'callee': 'rtp',
        'allowed_codecs': ['PCMA', 'PCMU'], 'preferred_codecs': ['PCMA'],
        'telephone_event': sys.argv[3] in ('keep', 'to-info')}}
    if sys.argv[6] == '0' or sys.argv[3] == 'keep':
        profile['media_profiles']['g711']['strict_rtp_payloads'] = sys.argv[6] == '1'
    if sys.argv[3] == 'to-info':
        profile['media_profiles']['g711']['rtp_to_sip_info'] = True
    for route in profile['routes']:
        route['media_profile'] = 'g711'
if sys.argv[5] in ('convert', 'unnegotiated'):
    profile['media_profiles'] = {'dtmf': {'caller': 'rtp', 'callee': 'rtp', 'sip_info_to_rtp': True}}
    for route in profile['routes']:
        route['media_profile'] = 'dtmf'
if sys.argv[4] in ('1', 'cancel') or '1' in sys.argv[7:9] or sys.argv[10] != '0' or sys.argv[11] != '0':
    profile['trunks'].append({'id': 'pbx_secondary', 'direction': 'inbound',
        'address': '192.168.56.41', 'port': 5060, 'transport': sys.argv[1]})
    profile['routes'] += [dict(route, inbound='pbx_secondary') for route in profile['routes']]
for trunk in profile['trunks']:
    if trunk['direction'] == 'inbound':
        if sys.argv[7] == '1':
            trunk['max_caps'] = 2
        if sys.argv[8] == '1':
            trunk['max_sessions'] = 1
if sys.argv[10] != '0':
    profile['global_max_caps'] = 2
    if sys.argv[10] == 'mixed':
        primary = next(trunk for trunk in profile['trunks'] if trunk['id'] == 'pbx')
        primary.update(max_caps=1, max_sessions=1)
        profile['ip_groups'] = {'site_a': {'members': ['pbx', 'pbx_secondary'], 'max_sessions': 2}}
if sys.argv[11] != '0':
    mode = sys.argv[11]
    if mode == 'caps':
        profile['global_max_caps'] = 3
    if mode in ('sessions', 'direction-sessions'):
        profile['ip_groups'] = {'site_a': {'members': ['pbx', 'pbx_secondary'], 'max_sessions': 2}}
        for trunk in profile['trunks']:
            if trunk['direction'] == 'inbound':
                trunk['max_sessions'] = 1
        profile['trunks'].append({'id': 'pbx_independent', 'direction': 'inbound',
            'address': '192.168.56.43', 'port': 5060, 'transport': sys.argv[1]})
        profile['routes'] += [dict(route, inbound='pbx_independent')
                              for route in profile['routes'] if route['inbound'] == 'pbx']
    groups = profile['route_groups'] = {}
    for route in profile['routes']:
        trunk = route.pop('outbound')
        groups[trunk] = {'strategy': 'priority', 'currency': 'BRL',
                         'members': [{'trunk': trunk, 'priority': 1, 'cost_micros_per_minute': 10}]}
        route['route_group'] = trunk
    for group in groups.values():
        if mode == 'caps':
            group['max_caps'] = 1
        if mode in ('sessions', 'direction-sessions'):
            group['max_sessions'] = 2 if mode == 'direction-sessions' else 1
    if mode.startswith('direction-'):
        quota = 'max_caps' if mode == 'direction-caps' else 'max_sessions'
        profile['direction_limits'] = {key: {quota: 1} for key in ('inbound', 'outbound')}
        if mode == 'direction-caps':
            profile['direction_limits']['inbound'][quota] = 2
        for route in profile['routes']:
            incoming = route['number'] == sys.argv[12] and route['inbound'] != 'pbx_independent'
            route['call_direction'] = 'inbound' if incoming else 'outbound'
    else:
        direct = 'operator_b' if sys.argv[12] == '7000' else 'operator_a'
        profile['routes'].append({'inbound': 'pbx_secondary', 'number': '7998', 'outbound': direct})
if sys.argv[9] != '0':
    profile['ip_groups'] = {'site_a': {'members': ['pbx', 'pbx_secondary'], 'max_sessions': int(sys.argv[9])}}
    profile['trunks'].append({'id': 'pbx_independent', 'direction': 'inbound',
        'address': '192.168.56.43', 'port': 5060, 'transport': sys.argv[1]})
    profile['routes'] += [dict(route, inbound='pbx_independent') for route in profile['routes'] if route['inbound'] == 'pbx']
    if sys.argv[9] == '2':
        next(trunk for trunk in profile['trunks'] if trunk['id'] == 'pbx_secondary').pop('max_sessions')
Path(sys.argv[2]).write_text(json.dumps(profile))
PY
    identity=${LUMINOR_LAB_NG_CONTEXT_IDENTITY:-0}
    [[ $identity == 0 || $identity == 1 ]]
    identity_args=()
    if [[ $identity == 1 ]]; then identity_args=(--ng-context-identity); fi
    python3 engines/opensips/compile-trunks.py "$out/profile.json" \
        --out "$out/config/opensips-p1.cfg" "${identity_args[@]}"
    mv "$out/config/opensips-p1.cfg" "$out/config/opensips.cfg"
    if [[ $p2_session_timeout == 1 ]]; then
        sed -i '/^modparam("b2b_entities", "db_mode"/i modparam("tm", "fr_timeout", 2)' "$out/config/opensips.cfg"
    fi
    if [[ $p2_early_cancel == 1 ]]; then
        sed -i '/^loadmodule "maxfwd.so"$/a loadmodule "cfgutils.so"' "$out/config/opensips.cfg"
        sed -i '/^    if (.*t_was_cancelled()/i\    if ($hdr(X-Lab-Early-Cancel) == "1") { usleep(500000); }' "$out/config/opensips.cfg"
        grep -Fq 'usleep(500000)' "$out/config/opensips.cfg"
    fi
    sed -i "s/7000/$number/g" "$out/p0-uac.xml" "$out/p0-uas.xml"
fi
if [[ -n $dtmf && -z $mixed_info_leg ]]; then
    sed -i -e 's/\r$//' -e 's/RTP\/AVP 8$/RTP\/AVP 0 8 9 101/' \
        -e '/^a=rtpmap:8 PCMA\/8000/a a=rtpmap:9 G722/8000\na=rtpmap:101 telephone-event/8000\na=fmtp:101 0-15' "$out/p0-uac.xml"
    if [[ $dtmf == keep || $dtmf == to-info ]]; then
        sed -i -e 's/\r$//' -e 's/RTP\/AVP 8$/RTP\/AVP 8 101/' \
            -e '/^a=rtpmap:8 PCMA\/8000/a a=rtpmap:101 telephone-event/8000\na=fmtp:101 0-15' "$out/p0-uas.xml"
    fi
fi
rtp_payload=101
if [[ -n $mixed_info_leg ]]; then
    rtp_peer=uas
    rtp_payload=96
    if [[ $mixed_info_leg == callee ]]; then rtp_peer=uac rtp_payload=101; fi
    sed -i -e 's/\r$//' -e "s/RTP\/AVP 8$/RTP\/AVP 8 $rtp_payload/" \
        -e "/^a=rtpmap:8 PCMA\/8000/a a=rtpmap:$rtp_payload telephone-event/8000\na=fmtp:$rtp_payload 0-15" \
        "$out/p0-$rtp_peer.xml"
fi
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw "$out/uac.alaw"
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw "$out/uas.alaw"
uac_pcap_port=() uas_pcap_port=()
rtp_peers=()
case "$dtmf" in
    keep|probe-strip|to-info) rtp_peers=(uac uas) ;;
    mixed-caller|mixed-callee) rtp_peers=("$rtp_peer") ;;
esac
for peer in "${rtp_peers[@]}"; do
    if [[ $peer == uac ]]; then
        port=21000 digit=5 event_duration=120
        uac_pcap_port=(-mp "$port")
    else
        port=22000 digit=9 event_duration=240
        uas_pcap_port=(-mp "$port")
    fi
    if [[ $dtmf == keep || $dtmf == probe-strip ]]; then event_duration=100; fi
    python3 lab/sipp/make-pcma-dtmf.py "$out/$peer.alaw" "$digit" --duration "$event_duration" \
        --payload "$rtp_payload" > "$out/$peer-rtp.txt"
    text2pcap -q -t '%s.%f' -u "$port,20000" "$out/$peer-rtp.txt" "$out/$peer-rtp.pcap"
    if [[ $withdraw_event == 1 ]]; then
        python3 lab/sipp/make-pcma-dtmf.py "$out/$peer.alaw" "$digit" --start-packet 207 > "$out/$peer-rtp-after.txt"
        text2pcap -q -t '%s.%f' -u "$port,20000" "$out/$peer-rtp-after.txt" "$out/$peer-rtp-after.pcap"
    fi
    sed -i -e 's/rtpstream_audio_port/media_port/' \
        -e "s/rtp_stream=\"$peer.alaw,1,8\"/play_pcap_audio=\"$peer-rtp.pcap\"/" "$out/p0-$peer.xml"
done
if [[ $withdraw_event == 1 ]]; then
    python3 lab/sipp/add-info-dialog.py "$out" --withdraw-telephone-event "${reinvite[@]}"
fi
if [[ $dtmf == to-info ]]; then python3 lab/sipp/add-info-dialog.py "$out" --from-rtp; fi
if [[ -n $mixed_info_leg ]]; then
    python3 lab/sipp/add-info-dialog.py "$out" --mixed-info-leg "$mixed_info_leg" "${reinvite[@]}"
fi
if [[ $sip_info == 1 ]]; then python3 lab/sipp/add-info-dialog.py "$out"; fi
if [[ $sip_info == convert || $sip_info == unnegotiated ]]; then
    sdp_fixtures=("$out/p0-uac.xml")
    info_retransmission=()
    conversion=unnegotiated
    if [[ $sip_info == convert ]]; then
        sdp_fixtures+=("$out/p0-uas.xml")
        conversion=negotiated
        if [[ $transport == udp ]]; then
            info_retransmission=(--retransmit)
            uac_retransmission=(-nr)
        fi
    fi
    sed -i -e 's/\r$//' -e 's/RTP\/AVP 8$/RTP\/AVP 8 101/' \
        -e '/^a=rtpmap:8 PCMA\/8000/a a=rtpmap:101 telephone-event/8000\na=fmtp:101 0-15' \
        "${sdp_fixtures[@]}"
    python3 lab/sipp/add-info-dialog.py "$out" --convert "$conversion" "${info_retransmission[@]}"
fi
uas=p0-uas.xml
if [[ $mode == g729 ]]; then
    cc -Wall -Wextra -O2 lab/sipp/make-g729-tone.c -o "$out/make-tone" -lbcg729 -lm
    "$out/make-tone" > "$out/uas.g729"
    uas=p0-uas-g729.xml
fi
pids=()
cleanup() {
    if ((${#pids[@]})); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
if [[ $test_kernel == 1 ]]; then
    export LUMINOR_MEDIA_MODE=KERNEL LUMINOR_MEDIA_KERNEL_TABLE=42 LUMINOR_MEDIA_NFT_CHAIN=luminor_rtpengine
    kernel_dir=/proc/rtpengine/$LUMINOR_MEDIA_KERNEL_TABLE
    [[ -w /proc/rtpengine/control && ! -e $kernel_dir ]]
    media_binary=/usr/lib/luminor/sbc/rtpengine/rtpengine
    "${candidate:-$media_binary}" --config-file="$out/config/rtpengine.conf" --table="$LUMINOR_MEDIA_KERNEL_TABLE" \
        --nftables-chain="$LUMINOR_MEDIA_NFT_CHAIN" --nftables-base-chain=INPUT --nftables-family=ip --nftables-start
    nft list ruleset > "$out/kernel-firewall-before.txt"
fi
python3 -u lab/run-p0-sbc.py --config-dir "$out/config" --module-dir "$module_dir" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
pids+=("$engine")
for ((attempt=0; attempt<70; attempt++)); do
    kill -0 "$engine"
    if ss -H "$listener_flag" | grep -q '192.168.56.20:5060'; then break; fi
    sleep .25
done
ss -H "$listener_flag" | grep -q '192.168.56.20:5060'
python3 lab/rtpengine_ng.py list > "$out/sessions-before.json"
if [[ $p2_caps == 1 || $p2_global_caps != 0 || $p2_route_check != 0 || ( $p2_sessions == 1 && $p2_limits == 0 ) ]]; then
    admission=caps
    check_options=()
    egress_count=3
    if [[ $p2_sessions == 1 ]]; then
        admission=trunk-sessions
        check_options=(--sessions)
        egress_count=5
    fi
    if [[ $p2_session_timeout == 1 ]]; then
        admission=trunk-timeout
        check_options=(--timeout)
        egress_count=1
    fi
    if [[ $p2_global_caps != 0 ]]; then
        admission=global-caps
        check_options=(--global-caps "$p2_global_caps")
        egress_count=2
    elif [[ $p2_route_caps == 1 ]]; then
        admission=route-group-caps
        check_options=(--route-group-caps)
    elif [[ $p2_route_sessions == 1 ]]; then
        admission=route-group-sessions
        check_options=(--route-group-sessions)
        egress_count=4
    elif [[ $p2_direction != 0 ]]; then
        admission="direction-$p2_direction"
        check_options=(--direction "$p2_direction")
        egress_count=3
        if [[ $p2_direction == sessions ]]; then egress_count=4; fi
    elif [[ $p2_early_cancel == 1 ]]; then
        admission=early-cancel
        check_options=(--early-cancel)
        egress_count=0
    elif [[ $p2_group_slots != 0 ]]; then
        admission=ip-group
        check_options=(--ip-group-slots "$p2_group_slots")
        egress_count=3
        if [[ $p2_group_slots == 1 ]]; then egress_count=4; fi
    fi
    tcpdump --immediate-mode -ni lo -U -s0 -w "$out/$admission.pcap" 'udp port 5060 or udp port 2223' \
        > "$out/$admission-tcpdump.log" 2>&1 &
    admission_capture=$!
    pids+=("$admission_capture")
    sleep .25
    kill -0 "$admission_capture"
    python3 lab/check-p2-sip-admission.py "$number" "${check_options[@]}" | tee "$out/$admission.json"
    kill -TERM "$admission_capture"
    wait "$admission_capture"
    tshark -r "$out/$admission.pcap" -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID > "$out/$admission-egress.txt"
    [[ $(sort -u "$out/$admission-egress.txt" | wc -l) == "$egress_count" ]]
    [[ $p2_session_timeout == 1 || $(wc -l < "$out/$admission-egress.txt") == "$egress_count" ]]
    if [[ $p2_early_cancel == 1 || $p2_global_caps != 0 || $p2_route_check != 0 ]]; then
        tshark -r "$out/$admission.pcap" -Y 'udp.dstport == 2223 && udp contains "7:command5:offer"' \
            -T fields -e frame.number > "$out/$admission-offers.txt"
        [[ $(wc -l < "$out/$admission-offers.txt") == "$egress_count" ]]
    fi
    if [[ $p2_caps == 1 || $p2_global_caps != 0 || $p2_route_caps == 1 || $p2_direction == caps ]]; then sleep 1.1; fi
fi
if [[ $p2_limits == cancel || $p2_codec_quota == 1 ]]; then
    tcpdump --immediate-mode -ni lo -U -s0 -w "$out/cancel.pcap" 'udp port 5060 or udp port 2223' \
        > "$out/tcpdump.log" 2>&1 &
    capture=$!
    pids+=("$capture")
    sleep .25
    kill -0 "$capture"
    cancel_case=sip-cancel
    if [[ $p2_codec_quota == 1 ]]; then cancel_case=codec-cancel; fi
    python3 lab/check-p2-rtp-limits.py "$cancel_case" --number "$number" | tee "$out/cancel.jsonl"
    kill -TERM "$capture"
    wait "$capture"
    tshark -r "$out/cancel.pcap" -Y 'udp.port == 2223' -T fields -e udp.payload |
        python3 -c 'import json, sys
with open(sys.argv[1]) as f:
    _, released = map(json.loads, f)
session = released["session"].encode()
session_field = b"7:call-id" + str(len(session)).encode() + b":" + session
deleted = set()
confirmed = False
for line in sys.stdin:
    cookie, _, body = bytes.fromhex(line).partition(b" ")
    if session_field in body and b"7:command6:delete" in body:
        deleted.add(cookie)
    elif cookie in deleted and b"6:result2:ok" in body:
        confirmed = True
if not confirmed:
    raise SystemExit("missing successful NG delete for the cancelled session")
print("PASS: captured NG delete acknowledged for the CANCEL session")' "$out/cancel.jsonl" | tee "$out/cleanup.txt"
    tshark -r "$out/cancel.pcap" -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID | sort -u > "$out/cancel-egress.txt"
    python3 -c 'import json, sys
with open(sys.argv[1]) as f:
    _, released = map(json.loads, f)
with open(sys.argv[2]) as f:
    assert f.read().splitlines() == [released["egress_call_id"]]
print("PASS: only the pending INVITE reached an egress trunk")' "$out/cancel.jsonl" "$out/cancel-egress.txt"
fi
if [[ $p2_limits == cancel ]]; then
    recovery_uac=192.168.56.41
    if [[ $p2_sessions == 1 ]]; then recovery_uac=192.168.56.10; fi
    LUMINOR_LAB_UAC_IP=$recovery_uac bash "$repo/lab/sipp/verify-published-call.sh" \
        "$out/cancel-recovery" 192.168.56.20 "$number" "$uas_ip" | tee "$out/cancel-recovery.log"
    for peer in uac uas; do
        grep -Fq "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" "$out/cancel-recovery.log"
    done
    if [[ $p2_sessions == 1 ]]; then
        LUMINOR_LAB_UAC_IP=192.168.56.41 bash "$repo/lab/sipp/verify-published-call.sh" \
            "$out/failed-offer-recovery" 192.168.56.20 "$number" "$uas_ip" | tee "$out/failed-offer-recovery.log"
        for peer in uac uas; do
            grep -Fq "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" "$out/failed-offer-recovery.log"
        done
    fi
    python3 lab/rtpengine_ng.py list | tee "$out/sessions-after.json" |
        python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]'
    exit 0
fi
if [[ $strict_unsupported == 1 ]]; then
    cd -- "$out"
    python3 - "$number" <<'PY'
from pathlib import Path
import sys

fixture = Path("p0-uac.xml").read_text()
invite = fixture.split("</send>", 1)[0] + "</send>"
ack = fixture.split('  <recv response="200" rrs="true" timeout="10000"/>', 1)[1].split("</send>", 1)[0] + "</send>"
ack = ack.replace("ACK [next_url]", f"ACK sip:{sys.argv[1]}@[remote_ip]:[remote_port]")
scenario = invite + '\n  <recv response="100" optional="true"/>\n  <recv response="503" timeout="5000"/>' + ack
Path("strict-503.xml").write_text(scenario.replace("[branch]", "z9hG4bK-strict-[call_number]") + "\n</scenario>\n")
PY
    tcpdump --immediate-mode -ni lo -U -s 0 -w call.pcap 'port 5060 or udp port 2223' > tcpdump.log 2>&1 &
    capture=$!
    pids+=("$capture")
    sleep .25
    sipp 192.168.56.20:5060 -sf strict-503.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 "${sipp_transport[@]}" \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
        -timeout 7s -timeout_error > strict-503.log 2>&1
    python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json
    kill -TERM "$capture"
    wait "$capture"
    tshark -r call.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID > strict-egress-invites.txt
    [[ ! -s strict-egress-invites.txt ]]
    python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
    grep -Fq 'RTPengine did not confirm strict-payloads' engines/opensips.log
    echo 'PASS: caller received 503, no trunk INVITE and zero media sessions'
    exit 0
fi
if [[ $mode == pcma && $collect_baseline == 1 ]]; then
    python3 lab/collect-p0.py --out "$out/baseline-idle" --scenario idle --count 6
fi
tcpdump --immediate-mode -ni lo -U -s 0 -w "$out/call.pcap" "$capture_filter" > "$out/tcpdump.log" 2>&1 &
capture=$!
pids+=("$capture")
cd -- "$out"
if [[ $mixed_failover == 1 ]]; then
    sipp -sf "$repo/lab/sipp/p5-failover-primary.xml" -i 192.168.56.32 -p 5060 \
        "${sipp_transport[@]}" -m 1 -l 1 -timeout 15s -timeout_error > primary.log 2>&1 &
    primary=$!
    pids+=("$primary")
fi
sipp -sf "$uas" -i "$uas_ip" -p 5060 -mi "$uas_ip" "${sipp_transport[@]}" \
    "${uas_pcap_port[@]}" -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -trace_err \
    -timeout 30s -timeout_error > uas.log 2>&1 &
receiver=$!
pids+=("$receiver")
sleep .5
if [[ $mode == pcma && $collect_baseline == 1 ]]; then
    python3 "$repo/lab/collect-p0.py" --out "$out/baseline-pcma" --scenario pcma-1call --count 8 &
    baseline=$!
    pids+=("$baseline")
    for ((attempt=0; attempt<50; attempt++)); do
        kill -0 "$baseline"
        if grep -qs '^sampling_started' baseline-pcma/run.txt; then break; fi
        sleep .1
    done
    grep -q '^sampling_started' baseline-pcma/run.txt
fi
sipp 192.168.56.20:5060 -sf p0-uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 "${sipp_transport[@]}" \
    "${uac_pcap_port[@]}" "${uac_retransmission[@]}" -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
    -timeout 30s -timeout_error > uac.log 2>&1 &
caller=$!
pids+=("$caller")
if [[ $test_kernel == 1 && $withdraw_event == 1 ]]; then
    sleep 4.28
elif [[ $test_kernel == 1 ]]; then
    sleep 4
else
    sleep 2
fi
python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json
if [[ $test_kernel == 1 ]]; then
    call_id=$(python3 -c 'import json, sys; call, = json.load(sys.stdin)["calls"]; print(call)' < sessions-active.json)
    python3 "$repo/lab/rtpengine_ng.py" query "$call_id" > streams-active.json
    cat "$kernel_dir/list" > kernel-active.txt
    if [[ $withdraw_event == 1 ]]; then
        sleep 7.8
        python3 "$repo/lab/rtpengine_ng.py" query "$call_id" > streams-after-reinvite.json
        cat "$kernel_dir/list" > kernel-after-reinvite.txt
    fi
    python3 - "$withdraw_event" <<'PY'
import json
from pathlib import Path
import re
import sys

def kernel_pcma(streams_file, kernel_file):
    streams = [stream for stream in json.loads(Path(streams_file).read_text())["streams"] if stream["rtp"]]
    assert len(streams) == 2 and all(stream["last_kernel_packet"] > 0 for stream in streams), streams
    flows = {}
    for block in Path(kernel_file).read_text().split("local inet4 ")[1:]:
        address, _, stats = block.partition("\n")
        count = re.search(r"RTP payload type\s+8:\s+\d+ bytes,\s+(\d+) packets", stats)
        if "PT-filter" in stats and count:
            flows[int(address.rsplit(":", 1)[1])] = int(count[1])
    assert set(flows) == {stream["local_port"] for stream in streams} and all(flows.values()), flows
    return flows

before = kernel_pcma("streams-active.json", "kernel-active.txt")
print(f"PASS: kernel forwarded PCMA on both filtered streams: {before}")
if sys.argv[1] == "1":
    after = kernel_pcma("streams-after-reinvite.json", "kernel-after-reinvite.txt")
    assert all(count == 200 for count in before.values()), before
    assert after.keys() == before.keys() and all(count == 400 for count in after.values()), after
    print(f"PASS: kernel PCMA counters progressed after re-INVITE: {after}")
PY
fi
if [[ $dtmf == to-info ]]; then
    python3 - <<'PY'
import json
import socket
from pathlib import Path

call_id, = json.loads(Path("sessions-active.json").read_text())["calls"]
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
    target = ("127.0.0.1", 41999)
    client.sendto(b'{"type":', target)
    client.sendto(b'[]', target)
    client.sendto(json.dumps({
        "type": "DTMF", "callid": call_id, "source_tag": "from_tag",
        "source_label": "a" * 32, "event": 1, "duration": 100,
    }).encode(), target)
PY
fi
sip_saturation_status=0
if [[ $p2_codec_quota == 1 ]]; then
    python3 "$repo/lab/check-p2-rtp-limits.py" codec-saturation | tee codec-saturation.jsonl
elif [[ $p2_codec_quota == zero ]]; then
    python3 "$repo/lab/check-p2-rtp-limits.py" codec-zero | tee codec-zero.json
fi
if ((${#limits[@]})); then
    python3 "$repo/lab/check-p2-rtp-limits.py" saturated | tee relay-saturation.json
    if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
        python3 "$repo/lab/check-p2-rtp-limits.py" sip-saturated --number "$number" | tee sip-saturation.json || sip_saturation_status=$?
    fi
fi
wait "$caller"
wait "$receiver"
if [[ $mixed_failover == 1 ]]; then wait "$primary"; fi
python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json
if [[ $p2_caps == 1 || $p2_global_caps != 0 || $p2_route_check != 0 || $p2_sessions == 1 || $p2_codec_quota == zero ]]; then
    python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
fi
if [[ $test_kernel == 1 ]]; then
    cat "$kernel_dir/list" > kernel-after-bye.txt
    [[ ! -s kernel-after-bye.txt ]]
fi
sleep .25
kill -TERM "$capture"
wait "$capture"
if [[ $p2_codec_quota == 1 ]]; then
    python3 "$repo/lab/check-p2-rtp-limits.py" codec-race | tee codec-race.json
fi
if [[ $p2_sessions == 1 ]]; then
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/trunk-session-after-bye" 192.168.56.20 "$number" "$uas_ip" \
        | tee trunk-session-after-bye.log
    for peer in uac uas; do
        grep -Fq "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" trunk-session-after-bye.log
    done
    python3 "$repo/lab/rtpengine_ng.py" list | tee trunk-session-final.json |
        python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]'
fi
if ((${#limits[@]})); then
    if [[ -f sip-saturation.json && $sip_saturation_status == 0 && -z $dtmf && $sip_info == 0 ]]; then
        python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
        LUMINOR_LAB_UAC_IP=192.168.56.41 bash "$repo/lab/sipp/verify-published-call.sh" \
            "$out/cac-recovery" 192.168.56.20 "$number" "$uas_ip" | tee cac-recovery.log
        for peer in uac uas; do
            grep -Fq "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" cac-recovery.log
        done
        python3 "$repo/lab/rtpengine_ng.py" list > cac-recovery-sessions-after.json
        python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < cac-recovery-sessions-after.json
    fi
    python3 "$repo/lab/check-p2-rtp-limits.py" expire | tee relay-expiration.json
fi
if [[ $mode == pcma && $collect_baseline == 1 ]]; then
    wait "$baseline"
fi
if [[ $mode == pcma ]]; then
    tcpdump --immediate-mode -ni lo -U -s 0 -w acl.pcap 'port 5060' > acl-tcpdump.log 2>&1 &
    acl_capture=$!
    pids+=("$acl_capture")
    sleep .25
    python3 - "$number" <<'PY'
from pathlib import Path
import sys

invite = Path('p0-uac.xml').read_text().split('</send>', 1)[0] + '</send>'
for code, number in ((403, sys.argv[1]), (404, '7999')):
    scenario = invite.replace(sys.argv[1], number)
    Path(f'acl-{code}.xml').write_text(scenario + f'<recv response="{code}" timeout="3000"/>\n</scenario>\n')
PY
    for code in 403 404; do
        address=192.168.56.10
        if [[ $code == 403 ]]; then address=192.168.56.40; fi
        sipp 192.168.56.20:5060 -sf "acl-$code.xml" -i "$address" -p 5060 -mi "$address" "${sipp_transport[@]}" \
            -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
            -timeout 7s -timeout_error > "acl-$code.log" 2>&1
    done
    if [[ -n $mixed_info_leg ]]; then
        sed -e "s/7999/$number/g" -e 's/response="404"/response="488"/' acl-404.xml > dtmf-488.xml
        if [[ $mixed_info_leg == caller ]]; then
            sed -i -e 's/RTP\/AVP 8$/RTP\/AVP 8 101/' \
                -e '/^a=rtpmap:8 PCMA\/8000/a a=rtpmap:101 telephone-event/8000' dtmf-488.xml
        else
            sed -i -e 's/RTP\/AVP 8 101$/RTP\/AVP 8/' -e '/^a=rtpmap:101 /d' -e '/^a=fmtp:101 /d' dtmf-488.xml
        fi
        sipp 192.168.56.20:5060 -sf dtmf-488.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 "${sipp_transport[@]}" \
            -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
            -timeout 7s -timeout_error > dtmf-488.log 2>&1
    fi
    if [[ -n $dtmf && -z $mixed_info_leg ]]; then
        sed -e "s/7999/$number/g" -e 's/response="404"/response="488"/' \
            -e 's/RTP\/AVP 0 8 9 101/RTP\/AVP 9/' \
            -e '/^a=rtpmap:8 /d' -e '/^a=rtpmap:101 /d' -e '/^a=fmtp:101 /d' acl-404.xml > codec-488.xml
        sipp 192.168.56.20:5060 -sf codec-488.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 "${sipp_transport[@]}" \
            -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err \
            -timeout 7s -timeout_error > codec-488.log 2>&1
    fi
    if [[ $transport == udp && -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
        python3 - <<'PY' > signaling-guards.txt
import socket
import uuid

for method, source, domain, hops, expected in (
    ('OPTIONS', '192.168.56.10', '192.168.56.20', 70, 200),
    ('OPTIONS', '192.168.56.40', '192.168.56.20', 70, 403),
    ('OPTIONS', '192.168.56.10', '192.168.56.31', 70, 404),
    ('INVITE', '192.168.56.10', '192.168.56.20', 0, 483),
):
    identifier = uuid.uuid4().hex
    request = (
        f'{method} sip:7000@{domain}:5060 SIP/2.0\r\n'
        f'Via: SIP/2.0/UDP {source}:5060;branch=z9hG4bK{identifier}\r\n'
        f'From: <sip:6000@{source}>;tag={identifier}\r\n'
        f'To: <sip:7000@{domain}>\r\nCall-ID: {identifier}@{source}\r\n'
        f'CSeq: 1 {method}\r\nMax-Forwards: {hops}\r\nContent-Length: 0\r\n\r\n'
    )
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((source, 5060))
        sock.connect(('192.168.56.20', 5060))
        sock.settimeout(2)
        sock.send(request.encode('ascii'))
        while True:
            response = sock.recv(8192).decode('ascii')
            status = int(response.split(' ', 2)[1])
            if status >= 200:
                break
    print(f'{method} {source} -> {domain} Max-Forwards={hops}: {status}')
    if status != expected or f'Call-ID: {identifier}@{source}\r\n' not in response:
        raise SystemExit('Unexpected SIP response')
PY
    fi
    sleep .25
    kill -TERM "$acl_capture"
    wait "$acl_capture"
fi
before=()
if [[ $withdraw_event == 1 ]]; then
    last_ack=$(tshark -r call.pcap -Y 'sip.Method == "ACK"' -T fields -e frame.number | tail -1)
    [[ $last_ack =~ ^[0-9]+$ ]]
    before=(--through-frame "$last_ack")
fi
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uac.wav --endpoint 192.168.56.10 --port 21000 "${before[@]}" | tee extract-uac.txt
if [[ $mode == pcma ]]; then
    python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uas.wav --endpoint "$uas_ip" --port 22000 "${before[@]}" | tee extract-uas.txt
else
    tshark -r call.pcap -d udp.port==22000,rtp \
        -Y 'ip.src == 192.168.56.20 && ip.dst == 192.168.56.30 && udp.dstport == 22000 && rtp.p_type == 18' \
        -T fields -e rtp.payload |
        python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read().replace(":", "")))' > received-uas.g729
    ffmpeg -v error -f g729 -i received-uas.g729 -c:a pcm_s16le received-uas.wav
fi
tone_check=()
if [[ $mixed_info_leg == caller ]]; then tone_check=(--silence-tail UAC); fi
if [[ $mixed_info_leg == callee ]]; then tone_check=(--silence-tail UAS); fi
python3 "$repo/lab/sipp/check-pcma-tones.py" received-uac.wav received-uas.wav "${tone_check[@]}" | tee tones.txt
if [[ $p2_codec_quota == zero ]]; then
    quota_reply=$(tshark -n -r call.pcap -Y 'udp.srcport == 2223 && udp contains "Codec transcoding session limit reached"' \
        -T fields -e frame.number)
    [[ $quota_reply =~ ^[0-9]+$ ]]
    for peer in uac uas; do
        grep -Fq "received-$peer.wav: 200 packets, 0 duplicates, 0 missing samples" "extract-$peer.txt"
    done
    for port in 21000 22000; do
        after_refusal=$(tshark -n -r call.pcap -d "udp.port==$port,rtp" \
            -Y "frame.number > $quota_reply && ip.src == 192.168.56.20 && udp.dstport == $port && rtp.p_type == 8" \
            -T fields -e rtp.seq | wc -l)
        (( after_refusal > 0 ))
        printf 'PCMA forwarded after quota refusal to port %s: %s packets\n' "$port" "$after_refusal"
    done | tee codec-zero-forwarding.txt
fi
if [[ $withdraw_event == 1 ]]; then
    python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uac-after.wav --endpoint 192.168.56.10 --port 21000 --after-frame "$last_ack" | tee extract-uac-after.txt
    python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uas-after.wav --endpoint "$uas_ip" --port 22000 --after-frame "$last_ack" | tee extract-uas-after.txt
    python3 "$repo/lab/sipp/check-pcma-tones.py" received-uac-after.wav received-uas-after.wav | tee tones-after.txt
    for report in extract-uac.txt extract-uas.txt extract-uac-after.txt extract-uas-after.txt; do
        grep -Fq ': 200 packets, 0 duplicates, 0 missing samples' "$report"
    done
fi
info_check=()
if [[ $withdraw_event == 1 ]]; then info_check=(--withdraw-telephone-event "${reinvite[@]}"); fi
if [[ $sip_info == 1 ]]; then info_check=(--verify-info); fi
if [[ $dtmf == to-info ]]; then info_check=(--verify-info-from-rtp); fi
if [[ -n $mixed_info_leg ]]; then info_check=(--mixed-info-leg "$mixed_info_leg" "${reinvite[@]}"); fi
if [[ $mixed_failover == 1 ]]; then info_check+=(--retry-primary 192.168.56.32); fi
python3 "$repo/lab/sipp/check-sip-dialogs.py" call.pcap --uas "$uas_ip" "${info_check[@]}" | tee dialogs.txt
if [[ $sip_info != 0 ]]; then
    python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
fi
if [[ $sip_info == convert || $sip_info == unnegotiated ]]; then
    python3 "$repo/lab/sipp/check-rfc4733.py" call.pcap "$sip_info" --uas "$uas_ip" "${info_retransmission[@]}" | tee rfc4733.txt
fi
if [[ $mode == pcma ]]; then
    tshark -r acl.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID | sort -u > acl-egress-invites.txt
    [[ ! -s acl-egress-invites.txt ]]
fi
if [[ -n ${LUMINOR_LAB_P1_NUMBER:-} ]]; then
    incoming=$(tshark -r call.pcap -Y 'ip.src == 192.168.56.10 && sip.Method == "INVITE"' \
        -T fields -e sip.Call-ID | sort -u)
    [[ -n $incoming ]]
    tshark -r call.pcap -Y "ip.src == 192.168.56.20 && ip.dst == $uas_ip && sip.Method == \"INVITE\" && !sip.to.tag" -V > outbound-invite.txt
    grep -F "X-Luminor-Inbound-Call-ID: $incoming" outbound-invite.txt > correlation.txt
fi
if [[ -n $dtmf && -z $mixed_info_leg ]]; then
    expected='8 0'
    if [[ $dtmf == keep || $dtmf == to-info ]]; then expected+=' 101'; fi
    grep 'Media Description, name and address (m): audio' outbound-invite.txt > codec-offer.txt
    grep -Eq "RTP/AVP $expected[[:space:]]*$" codec-offer.txt
    if grep -Evq "RTP/AVP $expected[[:space:]]*$" codec-offer.txt; then exit 1; fi
fi
if [[ $dtmf == keep || $dtmf == probe-strip || $dtmf == to-info ]]; then
    python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
    notify_check=()
    if [[ $dtmf_notify == 1 ]]; then notify_check=(--notification-sessions sessions-active.json); fi
    python3 "$repo/lab/sipp/check-rfc4733.py" call.pcap "$dtmf" --uas "$uas_ip" "${notify_check[@]}" "${before[@]}" | tee rfc4733.txt
    if [[ $withdraw_event == 1 ]]; then
        python3 "$repo/lab/sipp/check-rfc4733.py" call.pcap probe-strip --uas "$uas_ip" --after-frame "$last_ack" 2>&1 | tee rfc4733-after.txt
    fi
fi
if [[ $strict_payloads == 1 ]]; then
    tshark -r call.pcap -Y 'udp.srcport == 2223' -T fields -e udp.payload |
        python3 -c 'import sys
expected = int(sys.argv[1])
replies = (bytes.fromhex(line.strip()) for line in sys.stdin)
confirmed = {reply.split(b" ", 1)[0] for reply in replies if b"15:strict-payloadsi1e" in reply}
if len(confirmed) != expected:
    raise SystemExit(f"Expected strict-payloads confirmation for {expected} NG transactions, got {len(confirmed)}")
print(f"PASS: RTPengine confirmed strict-payloads on {expected} offer/answer NG transactions")' "$((2 + 2 * withdraw_event))" | tee strict-confirmations.txt
fi
if [[ $dtmf == to-info ]]; then
    grep -Fq 'could not parse RTPengine notification as JSON' engines/opensips.log
    grep -Fq 'json is not an object' engines/opensips.log
fi
if [[ -n $mixed_info_leg ]]; then
    python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json
    python3 "$repo/lab/sipp/check-rfc4733.py" call.pcap "$dtmf" --uas "$uas_ip" | tee rfc4733.txt
fi
if [[ -f sip-saturation.json && $sip_saturation_status == 0 ]]; then
    rejected=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["call_id"])' < sip-saturation.json)
    tshark -r call.pcap -Y "sip.Call-ID == \"$rejected\" && sip.CSeq.seq == 1 && \
        ((ip.src == 192.168.56.20 && ip.dst == 192.168.56.41 && sip.Status-Code == 503 && sip.CSeq.method == \"INVITE\") || \
        (ip.src == 192.168.56.41 && ip.dst == 192.168.56.20 && sip.Method == \"ACK\"))" \
        -T fields -e sip.Method -e sip.Status-Code > sip-saturation-ack.tsv
    printf '\t503\nACK\t\n' | diff -u - sip-saturation-ack.tsv
    tshark -r call.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE" && !sip.to.tag' \
        -T fields -e sip.Call-ID | sort -u > sip-saturation-outbound.txt
    [[ $(wc -l < sip-saturation-outbound.txt) == 1 ]]
    if [[ -d cac-recovery ]]; then
        recovered=$(tshark -r cac-recovery/call.pcap -Y 'ip.src == 192.168.56.41 && sip.Method == "INVITE"' \
            -T fields -e sip.Call-ID | sort -u)
        [[ -n $recovered && $recovered != "$rejected" ]]
        tshark -r cac-recovery/call.pcap -Y 'ip.src == 192.168.56.20 && sip.Method == "INVITE"' -V |
            grep -F "X-Luminor-Inbound-Call-ID: $recovered" > cac-recovery/correlation.txt
    fi
fi
exit "$sip_saturation_status"
