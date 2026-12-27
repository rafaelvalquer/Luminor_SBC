#!/usr/bin/env bash
# Exercise native B2B retry and require anchored RTP on the alternate leg.
set -euo pipefail
umask 077
out=$(realpath -m -- "${1:?use a new evidence directory}")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
candidate=${LUMINOR_LAB_RTPENGINE_BINARY:-}
if [[ ${2:-} != --inside ]]; then
    if [[ -n $candidate ]]; then
        exec unshare --net --mount --propagation private -- "$BASH" "$0" "$out" --inside
    fi
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
ip link set lo up
for address in 192.168.56.{10,20,30,31}; do ip addr add "$address/32" dev lo; done
retries=${LUMINOR_LAB_FAILOVER_RETRIES:-1}
exhaust=${LUMINOR_LAB_FAILOVER_EXHAUST:-0}
early=${LUMINOR_LAB_FAILOVER_EARLY:-0}
cancel=${LUMINOR_LAB_FAILOVER_CANCEL:-0}
codec_quota=${LUMINOR_LAB_FAILOVER_CODEC_QUOTA:-0}
[[ $codec_quota == 0 || ( $codec_quota == 1 && $cancel == 1 && -n $candidate &&
    ${LUMINOR_LAB_P2_TRUNK_SESSIONS:-0} == 0 && ${LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS:-0} == 0 &&
    ${LUMINOR_LAB_P2_DIRECTION:-0} == 0 ) ]]
silent=${LUMINOR_LAB_FAILOVER_SILENT:-0}
[[ $silent == 0 || ( $silent == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 && $retries == 1 &&
    $cancel == 0 && $early == 0 && $exhaust == 0 && ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == udp ) ]]
media=${LUMINOR_LAB_FAILOVER_MEDIA:-0}
check_context_clear=${LUMINOR_LAB_CHECK_RTP_CONTEXT_CLEAR:-0}
[[ $check_context_clear == 0 || ( $check_context_clear == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 ) ]]
sdes=${LUMINOR_LAB_SDES_CALLEE:-0}
sdes_caller=${LUMINOR_LAB_SDES_CALLER:-0}
reinvite=${LUMINOR_LAB_SDES_REINVITE:-0}
relay_timeout=0
if [[ $reinvite == relay-timeout || $reinvite == answer-timeout ]]; then
    [[ $sdes == 1 && $sdes_caller == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 &&
       ${LUMINOR_LAB_REJECT_SDES_ANSWER:-0} == 0 ]]
    relay_timeout=1
fi
[[ $sdes_caller == 0 || ( $sdes_caller == 1 && $media == 0 && ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == tls ) ]]
[[ $sdes == 0 || ( $sdes == 1 && ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == tls && $media == 0 ) ]]
[[ $media == 0 || ( $media == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 && $exhaust == 0 &&
    $early == 0 && $cancel == 0 && ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 &&
    ${LUMINOR_LAB_PRIMARY_STATUS:-503} == 503 && ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == udp ) ]]
status=${LUMINOR_LAB_PRIMARY_STATUS:-503}
case $status in
    408) reason='Request Timeout' ;;
    486) reason='Busy Here' ;;
    500) reason='Server Internal Error' ;;
    502) reason='Bad Gateway' ;;
    503) reason='Service Unavailable' ;;
    504) reason='Server Time-out' ;;
    *) exit 2 ;;
esac
retry_code=$status
if [[ $status == 486 ]]; then retry_code=503; fi
if [[ $silent == 1 ]]; then retry_code=408; fi
[[ $status == 503 || $status == 486 || ${LUMINOR_LAB_COMPILED:-0} == 1 ]]
hmr=${LUMINOR_LAB_FAILOVER_HMR:-0}
[[ $hmr == 0 || ( $hmr == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 &&
    ( $status == 486 || $exhaust == 1 || $early == 1 ) && ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == udp ) ]]
status_map=${LUMINOR_LAB_FAILOVER_STATUS_MAP:-0}
caller_status=$status
if [[ $status_map == 1 ]]; then
    [[ ${LUMINOR_LAB_COMPILED:-0} == 1 && $exhaust == 1 && $hmr == 0 ]]
    caller_status=502
fi
uri_params=${LUMINOR_LAB_FAILOVER_URI_PARAMS:-0}
[[ $uri_params == 0 || ( $uri_params == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 &&
    ${LUMINOR_LAB_SIP_TRANSPORT:-udp} == udp && $status == 503 && $exhaust == 0 ) ]]
domain=${LUMINOR_LAB_FAILOVER_DOMAIN:-0}
[[ $domain == 0 || ( $domain == 1 && $uri_params == 1 ) ]]
replace_prefix=${LUMINOR_LAB_FAILOVER_REPLACE_PREFIX:-0}
[[ $replace_prefix == 0 || ( $replace_prefix == 1 && $uri_params == 1 ) ]]
regex_replace=${LUMINOR_LAB_FAILOVER_REGEX_REPLACE:-0}
[[ $regex_replace == 0 || ( $regex_replace == 1 && $uri_params == 1 && $replace_prefix == 0 ) ]]
e164=${LUMINOR_LAB_FAILOVER_E164:-0}
[[ $e164 == 0 || ( $e164 == 1 && $uri_params == 1 && $replace_prefix == 0 && $regex_replace == 0 && $hmr == 0 ) ]]
dialed_number=7000
if [[ $e164 == 1 ]]; then dialed_number=1132451234; fi
disabled=${LUMINOR_LAB_FAILOVER_DISABLED:-0}
[[ $disabled == 0 || ( $disabled == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 && $retries == 1 ) ]]
transport=${LUMINOR_LAB_SIP_TRANSPORT:-udp}
tcp_fault=${LUMINOR_LAB_FAILOVER_TCP_FAULT:-}
timeout_retry=${LUMINOR_LAB_FAILOVER_TIMEOUT_RETRY:-0}
if [[ $tcp_fault ]]; then
    [[ $retries == 1 && $silent == 0 && $disabled == 0 &&
       ( $tcp_fault == refused || $tcp_fault == closed ) &&
       ( $transport == tcp || ( $transport == tls && $sdes == 0 && $sdes_caller == 0 ) ) &&
       ( $timeout_retry == 0 || $timeout_retry == 1 ) ]]
    if [[ $timeout_retry == 1 ]]; then retry_code=408; fi
else
    [[ $timeout_retry == 0 ]]
fi
caller_id=${LUMINOR_LAB_VERIFY_CALLER_ID:-0}
dtmf_info_leg=${LUMINOR_LAB_SDES_DTMF_INFO_LEG:-}
[[ -z $dtmf_info_leg || ( ( $dtmf_info_leg == caller || $dtmf_info_leg == callee ) &&
    $transport == tls && ( $sdes == 1 || $sdes_caller == 1 ) && $caller_id == 0 &&
    ${LUMINOR_LAB_REJECT_SDES_ANSWER:-0} == 0 &&
    ( $reinvite == 0 || $reinvite == compatible-change || $reinvite == reverse-change ) ) ]] || exit 2
routing_v2=${LUMINOR_LAB_ROUTING_V2:-0}
nap_b_retry=${LUMINOR_LAB_NAP_B_RETRY:-0}
[[ $nap_b_retry == 0 || ( $nap_b_retry == 1 && $routing_v2 == 1 && $retries == 2 && $status == 503 ) ]]
if [[ $routing_v2 == 1 ]]; then
    [[ ${LUMINOR_LAB_COMPILED:-0} == 1 && $uri_params == 0 && $e164 == 0 &&
       $transport == udp && $silent == 0 && $codec_quota == 0 &&
       ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 && $status != 486 ]]
    wire_caller=6000
else
    wire_caller=lab
fi
if [[ $caller_id != 0 ]]; then
    [[ $caller_id == 1 && $transport == tls && $sdes == 1 && $sdes_caller == 1 &&
        ${LUMINOR_LAB_REJECT_SDES_ANSWER:-0} == 0 && ${LUMINOR_LAB_SDES_REINVITE:-0} == 0 ]] || exit 2
    export LUMINOR_LAB_SIP_FROM_USER=551132451234
    export LUMINOR_LAB_EXPECTED_FROM_URI=sip:+551132451235@192.168.56.20
fi
sipp_transport=()
listener_flag=-Hlun
sip_port=5060
if [[ $transport == tcp || $transport == tls ]]; then
    [[ ${LUMINOR_LAB_COMPILED:-0} == 1 && $exhaust == 0 && $early == 0 && $cancel == 0 &&
        ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 && ${LUMINOR_LAB_PRIMARY_STATUS:-503} == 503 ]]
    sipp_transport=(-t t1)
    listener_flag=-Hltn
else
    [[ $transport == udp ]]
fi
[[ $retries == 1 || ( $retries == 2 && ${LUMINOR_LAB_COMPILED:-0} == 1 ) ]]
[[ $exhaust == 0 || ( $exhaust == 1 && $retries == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 ) ]]
[[ $early == 0 || ( $early == 1 && $exhaust == 0 && $retries == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 ) ]]
[[ $cancel == 0 || ( $cancel == 1 && $early == 0 && $exhaust == 0 && $retries == 1 && ${LUMINOR_LAB_COMPILED:-0} == 1 ) ]]
if [[ $retries == 2 ]]; then ip addr add 192.168.56.32/32 dev lo; fi
mkdir -- "$out"
if [[ -n $candidate ]]; then
    source "$repo/lab/bind-rtpengine-candidate.sh"
    bind_rtpengine_candidate "$candidate" "$out"
fi
orphan=${LUMINOR_LAB_ORPHAN_EXPIRY:-0}
render_options=()
launcher_options=()
if [[ $reinvite == answer-timeout ]]; then
    render_options=(--rtp-timeout 5 --silent-timeout 5)
fi
if [[ $orphan == 1 ]]; then
    [[ $sdes == 1 && ${LUMINOR_LAB_REJECT_SDES_ANSWER:-0} == 0 && ${LUMINOR_LAB_SDES_REINVITE:-0} == 0 ]]
    render_options=(--rtp-timeout 5 --silent-timeout 5)
    launcher_options=(--verify-orphan-expiry)
fi
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config" "${render_options[@]}"
if [[ $transport == tls ]]; then
    sip_port=5061
    export LUMINOR_LAB_TLS_DIR="$out/pki"
    mkdir "$LUMINOR_LAB_TLS_DIR"
    bash "$repo/lab/generate-tls-lab-pki.sh" "$LUMINOR_LAB_TLS_DIR" P5-Lab-CA sbc uac uas > "$out/pki.log" 2>&1
    sipp_transport=(-t t1)
fi
compiler="$repo/engines/opensips/compile-trunks.py"
example="$repo/engines/opensips/templates/p1-trunks.example.json"
if [[ ${LUMINOR_LAB_COMPILED:-0} == 1 ]]; then
    python3 - "$example" "$out/profile.json" "$retries" "$transport" "$retry_code" "$media" "$sdes" \
        "$hmr" "$status_map" "$uri_params" "$domain" "$disabled" "$sdes_caller" "${LUMINOR_LAB_P2_CAPS:-0}" \
        "${LUMINOR_LAB_P2_TRUNK_SESSIONS:-0}" "${LUMINOR_LAB_P2_GLOBAL_CAPS:-0}" "${LUMINOR_LAB_P2_ROUTE_GROUP_CAPS:-0}" \
        "${LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS:-0}" "${LUMINOR_LAB_P2_DIRECTION:-0}" "$replace_prefix" "$regex_replace" "$e164" "$caller_id" "$routing_v2" <<'PY'
import json
import os
from pathlib import Path
import sys

example, output = map(Path, sys.argv[1:3])
retries = int(sys.argv[3])
verify_caller_id = sys.argv[-2] == "1"
dtmf_info_leg = os.environ.get("LUMINOR_LAB_SDES_DTMF_INFO_LEG")
profile = json.loads(example.read_text())
profile["route_groups"] = {"resilient": {"strategy": "priority", "currency": "BRL", "members": [
    {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
    {"trunk": "operator_b", "priority": 3, "cost_micros_per_minute": 10},
], "failover": {"retries": retries, "responses": [int(sys.argv[5])]}}}
if retries == 2:
    profile["trunks"].append({"id": "operator_retry", "direction": "outbound", "address": "192.168.56.32", "port": 5060})
    profile["route_groups"]["resilient"]["members"].append({"trunk": "operator_retry", "priority": 2,
                                                           "cost_micros_per_minute": 10})
for trunk in profile["trunks"]:
    trunk["transport"] = sys.argv[4]
    if (dtmf_info_leg == "caller" or (dtmf_info_leg and os.environ.get("LUMINOR_LAB_SDES_REINVITE") == "reverse-change")) and trunk["id"] == "pbx":
        trunk["reuse_tls_flow"] = True
    if verify_caller_id and trunk["id"] == "pbx":
        trunk["caller_id"] = {
            "allowed": ["551132451234", "+551132451235"],
            "replacement": "+551132451235",
        }
    if sys.argv[14] == "1" and trunk["direction"] == "inbound":
        trunk["max_caps"] = 1
    if sys.argv[15] == "1" and trunk["direction"] == "inbound":
        trunk["max_sessions"] = 1
if sys.argv[16] == "1":
    profile["global_max_caps"] = 1
if sys.argv[17] == "1":
    profile["route_groups"]["resilient"]["max_caps"] = 1
if sys.argv[18] == "1":
    profile["route_groups"]["resilient"]["max_sessions"] = 1
if sys.argv[4] == "tls":
    directory = output.parent / "pki"
    for trunk in profile["trunks"]:
        trunk["port"] = 5061
    profile["tls"] = {
        "certificate": str(directory / "sbc.pem"),
        "private_key": str(directory / "sbc-key.pem"),
        "ingress_ca": str(directory / "ca.pem"),
        "egress_ca": str(directory / "ca.pem"),
    }
profile["routes"] = [{"inbound": "pbx", "route_group": "resilient", "prefix": "70"}]
if sys.argv[19] == "sessions":
    profile["direction_limits"] = {"outbound": {"max_sessions": 1}}
    profile["routes"][0]["call_direction"] = "outbound"
if sys.argv[6] == "1":
    profile["media_profiles"] = {
        "voice": {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMA"],
                  "telephone_event": False},
    }
    profile["routes"][0]["media_profile"] = "voice"
if sys.argv[7] == "1" or sys.argv[13] == "1":
    caller = "sdes" if sys.argv[13] == "1" else "rtp"
    callee = "sdes" if sys.argv[7] == "1" else "rtp"
    profile["media_profiles"] = {
        "secure": {"caller": caller, "callee": callee, "allowed_codecs": ["PCMA"]},
    }
    if dtmf_info_leg:
        profile["media_profiles"]["secure"]["dtmf_info_leg"] = dtmf_info_leg
    profile["routes"][0]["media_profile"] = "secure"
if sys.argv[8] == "1":
    profile["header_rules"] = [
        {"name": "final", "priority": 10, "direction": "inbound", "message": "response",
         "method": "INVITE", "inbound": "pbx", "prefix": "70", "header": "X-Lab-Final",
         "operation": "add", "value": "busy", "status_codes": [486], "enabled": True},
        {"name": "exhausted", "priority": 20, "direction": "inbound", "message": "response",
         "method": "INVITE", "inbound": "pbx", "prefix": "70", "header": "X-Lab-Final",
         "operation": "add", "value": "exhausted", "status_codes": [503, 504], "enabled": True},
        {"name": "ringing", "priority": 10, "direction": "inbound", "message": "response",
         "method": "INVITE", "inbound": "pbx", "prefix": "70", "header": "X-Lab-Ringing",
         "operation": "add", "value": "alerting", "status_codes": [180], "enabled": True},
    ]
if sys.argv[9] == "1":
    profile["response_code_map"] = {"503": 502}
if sys.argv[10] == "1":
    profile["routes"][0]["uri_parameters"] = {"user": "phone", "x-screened": None}
if sys.argv[11] == "1":
    profile["routes"][0]["request_domain"] = "voice.example.invalid"
if sys.argv[20] == "1":
    profile["number_profiles"] = {"replace": {"replace_prefix": {"from": "70", "to": "55"}}}
    profile["routes"][0]["number_profile"] = "replace"
if sys.argv[21] == "1":
    profile["number_profiles"] = {"replace": {"regex_replace": {"pattern": "^70([0-9]{2})$", "replacement": "55$1"}}}
    profile["routes"][0]["number_profile"] = "replace"
if sys.argv[22] == "1":
    profile["ingress_number_normalization"] = {"pbx": {"e164": {"country": "BR"}}}
    profile["routes"][0]["prefix"] = "55"
if sys.argv[12] == "1":
    profile["route_groups"]["resilient"]["failover"]["retries"] = 2
    profile["trunks"].append({"id": "maintenance", "direction": "outbound",
                             "address": "192.168.56.32", "port": 5060, "transport": sys.argv[4]})
    profile["route_groups"]["resilient"]["members"].append(
        {"trunk": "maintenance", "priority": 2, "cost_micros_per_minute": 10, "enabled": False})
if sys.argv[-1] == "1":
    profile["trunks"][0]["caller_id"] = {"allowed": ["6000", "+551132451235"]}
    legacy, = profile.pop("routes")
    profile.setdefault("media_profiles", {"plain": {"caller": "rtp", "callee": "rtp"}})
    profile["routing_v2"] = {"routes": [{
        "id": "resilient", "name": "Resiliente", "description": "", "enabled": True,
        "priority": 1, "period": {}, "direction": "outbound", "inbound": "pbx",
        "target": {"group": "resilient"}, "media_profile": legacy.get("media_profile", "plain"),
        "a": {"filter": {"source": "original", "kind": "any"},
              "manipulation": {"source": "original", "kind": "replace", "value": "+551132451235"}},
        "b": {"filter": {"source": "normalized", "kind": "prefix", "value": "70"},
              "manipulation": {"source": "normalized", "kind": "regex", "expression": r"/^70([0-9]{2})$/55$1/"}},
    }]}
    if os.environ.get("LUMINOR_LAB_NAP_B_RETRY") == "1":
        profile["egress_number_policies"] = {
            "operator_a": {"b": {"mode": "replace", "manipulation": {
                "source": "original", "kind": "affix", "strip": 0, "prepend": "9", "append": "",
            }}},
            "operator_retry": {"b": {"mode": "compose", "manipulation": {
                "kind": "affix", "strip": 0, "prepend": "", "append": "1",
            }}},
            "operator_b": {"b": {"mode": "compose", "manipulation": {
                "kind": "affix", "strip": 0, "prepend": "8", "append": "",
            }}},
        }
output.write_text(json.dumps(profile))
PY
    python3 -I "$compiler" "$out/profile.json" --out "$out/config/p5-lab.cfg"
    if [[ $routing_v2 == 1 ]]; then
        python3 -I "$compiler" "$out/profile.json" --simulate-v2 pbx "$wire_caller" "$dialed_number" > "$out/simulation.json"
    else
        python3 "$compiler" "$out/profile.json" --simulate pbx "$dialed_number" > "$out/simulation.json"
    fi
    python3 - "$out/simulation.json" "$retries" "$retry_code" "$routing_v2" "$nap_b_retry" <<'PY'
import json
from pathlib import Path
import sys

decision = json.loads(Path(sys.argv[1]).read_text())
retries = int(sys.argv[2])
trunks = ["operator_b"] if retries == 1 else ["operator_retry", "operator_b"]
if sys.argv[4] == "1":
    assert decision["failover"] == {"mode": "inherit", "retries": retries, "responses": [int(sys.argv[3])]}
    assert [attempt["outbound"] for attempt in decision["attempts"]] == ["operator_a", *trunks]
    if sys.argv[5] == "1":
        assert [attempt["b"] for attempt in decision["attempts"]] == ["97000", "55001", "85500"]
else:
    group = decision["selected"]["group"]
    if group["failover"] != {"retries": retries, "responses": [int(sys.argv[3])], "trunks": trunks}:
        raise SystemExit(f'Unexpected failover policy: {group}')
PY
    mv -- "$out/config/p5-lab.cfg" "$out/config/opensips.cfg"
    if [[ $silent == 1 ]]; then
        sed -i '/^modparam("b2b_entities", "db_mode"/i modparam("tm", "fr_timeout", 2)' "$out/config/opensips.cfg"
    fi
else
python3 "$compiler" "$example" --out "$out/config/p5-lab.cfg"
python3 - "$out/config" "${LUMINOR_LAB_REANCHOR:-0}" <<'PY'
from pathlib import Path
import sys

directory = Path(sys.argv[1])
config = (directory / 'p5-lab.cfg').read_text()
original = 'if (!b2b_init_request("top hiding")) {'
assert config.count(original) == 1
config = config.replace(original, '''if (!b2b_server_new("inbound") || !b2b_client_new("primary", $ru) ||
        !b2b_init_request("p5_lab_failover", , , "p5_lab_reply")) {''')
config += '''
route[p5_lab_reply] {
    if ($rm == "INVITE" && $rs == 503 && $b2b_logic.entity(id) == "primary") {
        if (b2b_client_new("alternate", "sip:7000@192.168.56.31:5060") && b2b_bridge_retry("alternate")) {
            exit;
        }
    }
    b2b_handle_reply();
}
'''
if sys.argv[2] == '1':
    config = config.replace('        if (b2b_client_new("alternate"',
                            '        $b2b_logic.ctx(p5_retry_anchor) = "1";\n'
                            '        if (b2b_client_new("alternate"', 1)
    config += '''
local_route {
    if (is_method("INVITE") && !has_totag() && $b2b_logic.ctx(p5_retry_anchor) == "1") {
        $b2b_logic.ctx(p5_retry_anchor) = NULL;
        rtp_relay_engage("rtpengine");
    }
}
'''
(directory / 'opensips.cfg').write_text(config)
PY
fi
if [[ $relay_timeout == 1 ]]; then
    python3 "$repo/lab/configure-sdes-timeout-test.py" "$out/config/opensips.cfg" "$reinvite"
fi
if [[ $codec_quota == 1 ]]; then
    printf '\nmax-codec-transcoding-sessions = 1\n' >> "$out/config/rtpengine.conf"
    python3 - "$out/config/opensips.cfg" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
cfg = path.read_text()
engage = 'rtp_relay_engage("rtpengine")'
initial = '    if (!' + engage + ') {'
retry = '        ' + engage + ';'
flags = '$rtp_relay = "replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";'
if cfg.count(initial) != 1 or cfg.count(retry) != 1:
    raise SystemExit("expected distinct initial and retry media routes")
path.write_text(cfg.replace(initial, '    ' + flags + '\n' + initial)
                .replace(retry, '        ' + flags + '\n' + retry))
PY
fi
modules=${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}
engine= primary= alternate= capture= proxy= call=
cleanup() {
    for pid in "$call" "$capture" "$proxy" "$alternate" "$primary" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" --module-dir "$modules" \
    --logs "$out/engines" "${launcher_options[@]}" > "$out/launcher.log" 2>&1 &
engine=$!
for ((i=0; i<80; i++)); do
    kill -0 "$engine"
    if ss "$listener_flag" "sport = :$sip_port" | grep -F "192.168.56.20:$sip_port" > /dev/null; then break; fi
    sleep .1
done
ss "$listener_flag" "sport = :$sip_port" | grep -F "192.168.56.20:$sip_port" > /dev/null
if [[ $relay_timeout == 1 ]]; then
    export LUMINOR_LAB_RELAY_PID=$(pgrep -P "$engine" -x rtpengine)
    [[ $LUMINOR_LAB_RELAY_PID =~ ^[0-9]+$ ]]
fi
endpoint_port=$sip_port
if [[ $transport == tls ]]; then
    endpoint_port=5071
    egress=(192.168.56.30 192.168.56.31)
    if [[ $retries == 2 ]]; then egress+=(192.168.56.32); fi
    tls_options=()
    if [[ $reinvite == answer-timeout ]]; then tls_options=(--listen-caller); fi
    if [[ $tcp_fault ]]; then
        if [[ $tcp_fault == refused ]]; then egress=(192.168.56.31); fi
        tls_options+=(--egress-forward-source 192.168.56.20)
        export LUMINOR_LAB_CAPTURE_TLS_FIXTURE_SIP=1
    fi
    python3 -u "$repo/lab/sipp/p1-tls-endpoints.py" "$LUMINOR_LAB_TLS_DIR" "${tls_options[@]}" \
        --egress "${egress[@]}" > "$out/tls-endpoints.log" 2>&1 &
    proxy=$!
    for ((i=0; i<40; i++)); do
        if grep -qx READY "$out/tls-endpoints.log"; then break; fi
        kill -0 "$proxy"
        sleep .1
    done
    grep -qx READY "$out/tls-endpoints.log"
fi
mkdir "$out/primary"
if [[ $retries == 2 ]]; then [[ $status == 503 && ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 ]]; fi
if [[ $exhaust == 1 ]]; then [[ $status == 503 && ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 ]]; fi
if [[ $early == 1 ]]; then [[ $status == 503 && ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 ]]; fi
if [[ $cancel == 1 ]]; then [[ $status == 503 && ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 0 ]]; fi
primary_scenario="$repo/lab/sipp/p5-failover-primary.xml"
if [[ $silent == 1 ]]; then
    printf '<?xml version="1.0" encoding="UTF-8"?>\n<scenario name="Silent primary"><recv request="INVITE"/><pause milliseconds="4500"/></scenario>\n' > "$out/primary/silent.xml"
    primary_scenario="$out/primary/silent.xml"
fi
if [[ $status != 503 ]]; then
    sed "s/503 Service Unavailable/$status $reason/" "$primary_scenario" > "$out/primary/response.xml"
    primary_scenario="$out/primary/response.xml"
fi
if [[ $early == 1 ]]; then
    python3 - "$primary_scenario" "$out/primary/early.xml" <<'PY'
from pathlib import Path
import sys

source, output = map(Path, sys.argv[1:])
xml = source.read_text()
start = xml.index("  <send>")
end = xml.index("</send>", start) + len("</send>")
provisional = xml[start:end].replace("503 Service Unavailable", "180 Ringing")
output.write_text(xml[:start] + provisional + '\n  <pause milliseconds="250"/>\n' + xml[start:])
PY
    primary_scenario="$out/primary/early.xml"
fi
if [[ $tcp_fault == closed ]]; then
    python3 -B "$repo/lab/sipp/close-initial-tcp.py" "$endpoint_port" >"$out/primary/close.log" 2>&1 &
    primary=$!
elif [[ $tcp_fault != refused ]]; then
    (
        cd "$out/primary"
        exec sipp -sf "$primary_scenario" -i 192.168.56.30 -p "$endpoint_port" "${sipp_transport[@]}" \
            -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > sipp.log 2>&1
    ) &
    primary=$!
fi
if [[ $retries == 2 || $exhaust == 1 ]]; then
    alternate_ip=192.168.56.31
    if [[ $retries == 2 ]]; then alternate_ip=192.168.56.32; fi
    mkdir "$out/alternate"
    (
        cd "$out/alternate"
        exec sipp -sf "$primary_scenario" -i "$alternate_ip" -p "$endpoint_port" "${sipp_transport[@]}" \
            -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > sipp.log 2>&1
    ) &
    alternate=$!
fi
sleep .25
if [[ $primary ]]; then kill -0 "$primary"; fi
scenario="$repo/lab/sipp/p0-uac.xml"
if [[ $tcp_fault ]]; then
    sed 's/rrs="true" timeout="10000"/rrs="true" timeout="48000"/' "$scenario" >"$out/transport-uac.xml"
    scenario="$out/transport-uac.xml"
    export LUMINOR_LAB_CALL_TIMEOUT_SECONDS=55
fi
if [[ $media == 1 ]]; then
    sed -e 's/RTP\/AVP 8$/RTP\/AVP 8 9 101/' \
        -e '/^a=rtpmap:8 /a a=rtpmap:9 G722/8000\na=rtpmap:101 telephone-event/8000' \
        "$scenario" > "$out/media-uac.xml"
    scenario="$out/media-uac.xml"
fi
call_exit=0
if [[ ${LUMINOR_LAB_EXPECT_BLOCK:-0} == 1 || $status == 486 || $exhaust == 1 || $early == 1 || $cancel == 1 ]]; then
    mkdir "$out/call"
    tcpdump --immediate-mode -ni lo -U -s0 -w "$out/call/call.pcap" udp > "$out/call/tcpdump.log" 2>&1 &
    capture=$!
    sleep .25
    kill -0 "$capture"
    if [[ $codec_quota == 1 ]]; then
        python3 "$repo/lab/check-p2-rtp-limits.py" codec-cancel --callee-ip 192.168.56.31 > "$out/call-results.txt" 2>&1 ||
            call_exit=$?
    elif [[ $cancel == 1 ]]; then
        quota_check=()
        if [[ ${LUMINOR_LAB_P2_TRUNK_SESSIONS:-0} == 1 ]]; then
            quota_check=(--check-session-capacity)
        elif [[ ${LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS:-0} == 1 ]]; then
            quota_check=(--check-session-capacity "Route Group")
        elif [[ ${LUMINOR_LAB_P2_DIRECTION:-0} == sessions ]]; then
            quota_check=(--check-session-capacity Direction)
        fi
        python3 "$repo/lab/sip_cancel.py" --caller-user "$wire_caller" "${quota_check[@]}" > "$out/call-results.txt" 2>&1 || call_exit=$?
    else
    python3 - "$caller_status" "$early" "$wire_caller" <<'PY' > "$out/call-results.txt" 2>&1 || call_exit=$?
import socket
import sys
import uuid

identifier = uuid.uuid4().hex
uri = 'sip:7000@192.168.56.20:5060'
via = f'Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK{identifier};rport'
origin = f'From: <sip:{sys.argv[3]}@192.168.56.10>;tag={identifier}'
call_id = f'Call-ID: {identifier}@192.168.56.10'
target = f'To: <{uri}>'
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller:
    caller.bind(('192.168.56.10', 5060))
    caller.connect(('192.168.56.20', 5060))
    caller.settimeout(5)
    caller.send('\r\n'.join([f'INVITE {uri} SIP/2.0', via, origin, target, call_id, 'CSeq: 1 INVITE',
                            'Contact: <sip:lab@192.168.56.10:5060>', 'Max-Forwards: 70',
                            'Content-Length: 0', '', '']).encode('ascii'))
    saw_ringing = False
    while True:
        reply = caller.recv(8192).decode('ascii').split('\r\n')
        code = int(reply[0].split()[1])
        if code == 180:
            saw_ringing = True
        if code >= 200:
            break
    if sys.argv[2] == '1' and not saw_ringing:
        raise SystemExit('FAIL: caller did not receive the provisional 180')
    if not reply[0].startswith(f'SIP/2.0 {sys.argv[1]} ') or call_id.lower() not in [line.lower() for line in reply]:
        raise SystemExit(f'FAIL: unexpected final SIP response {reply[0]}')
    tagged_to = next(line for line in reply if line.lower().startswith('to:'))
    caller.send('\r\n'.join([f'ACK {uri} SIP/2.0', via, origin, tagged_to, call_id, 'CSeq: 1 ACK',
                            'Max-Forwards: 70', 'Content-Length: 0', '', '']).encode('ascii'))
print(f'PASS: caller received and acknowledged final {sys.argv[1]}')
PY
    fi
    sleep .2
    kill -TERM "$capture"
    wait "$capture"
    capture=
elif [[ $orphan == 1 ]]; then
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/call" 192.168.56.20 "$dialed_number" 192.168.56.31 "$scenario"         > "$out/call-results.txt" 2>&1 &
    call=$!
    for ((i=0; i<200; i++)); do
        if compgen -G "$out/call/uac_*_messages.log" > /dev/null &&
            grep -Ehq '^SIP/2.0 200 OK' "$out"/call/uac_*_messages.log; then break; fi
        kill -0 "$call"
        sleep .05
    done
    grep -Ehq '^SIP/2.0 200 OK' "$out"/call/uac_*_messages.log
    python3 "$repo/lab/rtpengine_ng.py" list > "$out/sessions-before-term.json"
    signaling_pid=$(pgrep -P "$engine" -x opensips)
    kill -TERM "$signaling_pid"
    wait "$engine"
    engine=
    wait "$call" || true
    call=
    grep -Fx 'Orphaned sessions after OpenSIPS exit: 1' "$out/launcher.log"
    grep -F 'PASS: orphaned RTPengine session expired' "$out/launcher.log"
    exit 0
else
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/call" 192.168.56.20 "$dialed_number" 192.168.56.31 "$scenario" \
        > "$out/call-results.txt" 2>&1 || call_exit=$?
fi
if [[ $primary ]]; then wait "$primary"; fi
primary=
if [[ $alternate ]]; then wait "$alternate"; alternate=; fi
cat "$out/call-results.txt"
if [[ $tcp_fault ]]; then
    options=()
    if [[ $tcp_fault == closed ]]; then options+=(--closed); fi
    if [[ $transport == tls ]]; then options+=(--tls); fi
    if [[ $timeout_retry == 1 ]]; then
        [[ $call_exit == 0 ]] || exit "$call_exit"
        options+=(--retry)
    fi
    python3 -B "$repo/lab/check-p1-tcp-failure.py" "$out/call/call.pcap" "${options[@]}" >"$out/transport-result.json"
    grep -Fxq '0 packets dropped by kernel' "$out/call/tcpdump.log"
    python3 "$repo/lab/rtpengine_ng.py" list >"$out/sessions-after.json"
    python3 -c 'import json, sys; result = json.load(sys.stdin); assert result["result"] == "ok" and not result["calls"]' \
        <"$out/sessions-after.json"
    sha256sum "$out/call/call.pcap" "$out/transport-result.json" "$out/sessions-after.json" >"$out/SHA256SUMS"
    echo "PASS: ${transport^^} $tcp_fault, retry by 408=$timeout_retry and no remaining media sessions"
    exit 0
fi
if [[ $transport == tls ]]; then
    grep -Eh '^INVITE sips?:' "$out"/primary/*_messages.log > "$out/primary-invite.txt"
    grep -Eh '^SIP/2.0 503 ' "$out"/primary/*_messages.log > "$out/primary-response.txt"
    if [[ $retries == 2 ]]; then
        grep -Eh '^INVITE sips?:' "$out"/alternate/*_messages.log > "$out/intermediate-invite.txt"
        grep -Eh '^SIP/2.0 503 ' "$out"/alternate/*_messages.log > "$out/intermediate-response.txt"
    fi
    if [[ $caller_id == 1 ]]; then
        failed_trunks=("$out/primary")
        if [[ $retries == 2 ]]; then failed_trunks+=("$out/alternate"); fi
        for trunk in "${failed_trunks[@]}"; do
            awk -v expected="From: <$LUMINOR_LAB_EXPECTED_FROM_URI>;tag=" '
                /^INVITE sips?:/ { invite = 1 }
                invite && /^From:/ { if (index($0, expected) == 1) found = 1; invite = 0 }
                END { exit !found }
            ' "$trunk"/*_messages.log
        done
        grep -F 'PASS: ingress response preserved the original From URI and tag' "$out/call/uac.log"
        grep -F 'PASS: authorized From URI and tag preserved in egress INVITE, ACK and BYE' "$out/call/uas.log"
    fi
    if [[ $sdes == 1 ]]; then
        media_line='^m=audio [0-9]+ RTP/SAVP 8[[:space:]]*$'
        if [[ $dtmf_info_leg == caller ]]; then media_line='^m=audio [0-9]+ RTP/SAVP 8 [0-9]+[[:space:]]*$'; fi
        grep -Eh "$media_line" "$out"/primary/*_messages.log > "$out/primary-media.txt"
        if [[ $retries == 2 ]]; then
            grep -Eh "$media_line" "$out"/alternate/*_messages.log > "$out/intermediate-media.txt"
        fi
        if [[ ${LUMINOR_LAB_REJECT_SDES_ANSWER:-0} != 0 ]]; then
            grep -F 'Incompatible dialog received ACK and BYE' "$out/call/uas.log"
        else
            grep -F 'PASS: authenticated and decrypted 200 PCMA packets over SRTP' "$out/call/uas.log"
        fi
    elif [[ $sdes_caller == 1 ]]; then
        media_line='^m=audio [0-9]+ RTP/AVP 8[[:space:]]*$'
        if [[ $dtmf_info_leg == caller ]]; then media_line='^m=audio [0-9]+ RTP/AVP 8 [0-9]+[[:space:]]*$'; fi
        grep -Eh "$media_line" "$out"/primary/*_messages.log > "$out/primary-media.txt"
        if [[ $retries == 2 ]]; then
            grep -Eh "$media_line" "$out"/alternate/*_messages.log > "$out/intermediate-media.txt"
        fi
        grep -Fx 'PASS: received 200 PCMA packets over RTP/AVP' "$out/call/uas.log"
    else
        grep -Eh '^INVITE sips?:' "$out"/call/uas_*_messages.log > "$out/alternate-invite.txt"
    fi
    tshark -r "$out/call/call.pcap" -Y 'tls.handshake.type == 1' \
        -T fields -e ip.src -e ip.dst | uniq > "$out/tls-handshakes.tsv"
    expected=$'192.168.56.10\t192.168.56.20\n192.168.56.20\t192.168.56.30'
    if [[ $retries == 2 ]]; then expected+=$'\n192.168.56.20\t192.168.56.32'; fi
    expected+=$'\n192.168.56.20\t192.168.56.31'
    if [[ $reinvite == answer-timeout ]]; then expected+=$'\n192.168.56.20\t192.168.56.10'; fi
    diff -u <(printf '%s\n' "$expected") "$out/tls-handshakes.tsv"
    echo 'PASS: TLS connections reached the primary and configured alternates in order'
    if [[ $dtmf_info_leg ]]; then
        rejected='ip.addr == 192.168.56.30'
        if [[ $retries == 2 ]]; then rejected+=' || ip.addr == 192.168.56.32'; fi
        tshark -n -r "$out/call/call.pcap" -d tcp.port==5071,sip \
            -Y 'tcp.port == 5071 && (sip.Method == "INVITE" || sip.Method == "ACK" || sip.Status-Code == 503)' \
            -T fields -e frame.number -e ip.src -e ip.dst -e tcp.srcport \
            -e sip.Method -e sip.Status-Code -e sip.Call-ID -e sip.CSeq.seq \
            > "$out/retry-transactions.tsv"
        awk -F '\t' -v retries="$retries" '
            {
                trunk = $4 == 5071 ? $2 : $3
                if (trunk == "192.168.56.31" && $5 == "INVITE" && !success) success = $1
                if (trunk != "192.168.56.30" && trunk != "192.168.56.32") next
                if (!$7 || $8 !~ /^[0-9]+$/) exit 1
                dialog = $7 FS $8
            }
            $5 == "INVITE" && !offer[trunk] { offer[trunk] = $1; key[trunk] = dialog; next }
            $6 == 503 && key[trunk] == dialog && !reject[trunk] { reject[trunk] = $1; next }
            $5 == "ACK" && key[trunk] == dialog && !ack[trunk] { ack[trunk] = $1; next }
            { exit 1 }
            END {
                primary = "192.168.56.30"; middle = "192.168.56.32"
                if (!success || !offer[primary] || reject[primary] <= offer[primary] || ack[primary] <= reject[primary])
                    exit 1
                if (retries == 2 && (offer[middle] <= ack[primary] || reject[middle] <= offer[middle] ||
                                    ack[middle] <= reject[middle] || success <= ack[middle]))
                    exit 1
                if (retries == 1 && success <= ack[primary]) exit 1
            }
        ' "$out/retry-transactions.tsv"
        echo 'PASS: each failed INVITE received 503 and a matching ACK in the captured SIP dialogue'
        tshark -n -r "$out/call/call.pcap" -Y "udp && ($rejected)" -T fields -e frame.number \
            > "$out/rejected-trunk-media.txt"
        test ! -s "$out/rejected-trunk-media.txt"
        python3 "$repo/lab/rtpengine_ng.py" list > "$out/sessions-after.json"
        python3 -c 'import json, sys; result = json.load(sys.stdin); assert result["result"] == "ok" and not result["calls"]' \
            < "$out/sessions-after.json"
    fi
else
status_filter="sip.Status-Code == $status || sip.Status-Code == $caller_status"
if [[ $cancel == 1 && ( ${LUMINOR_LAB_P2_TRUNK_SESSIONS:-0} == 1 || ${LUMINOR_LAB_P2_ROUTE_GROUP_SESSIONS:-0} == 1 ||
        ${LUMINOR_LAB_P2_DIRECTION:-0} == sessions || $codec_quota == 1 ) ]]; then
    if [[ $codec_quota == 1 ]]; then
        [[ $call_exit == 0 ]] || exit "$call_exit"
        denied=$(python3 -c 'import json, sys; print(json.loads(sys.stdin.readline())["rejected_call_id"])' < "$out/call-results.txt")
    else
        denied=$(sed -n 's/^quota_rejected_call_id=//p' "$out/call-results.txt")
    fi
    [[ $denied =~ ^[a-f0-9]{32}@192\.168\.56\.10$ ]]
    tshark -r "$out/call/call.pcap" -Y "sip.Call-ID == \"$denied\" && sip.CSeq.seq == 1 && \
        ((ip.src == 192.168.56.20 && ip.dst == 192.168.56.10 && sip.Status-Code == 503 && sip.CSeq.method == \"INVITE\") || \
        (ip.src == 192.168.56.10 && ip.dst == 192.168.56.20 && sip.Method == \"ACK\"))" \
        -T fields -e sip.Method -e sip.Status-Code > "$out/retry-quota-ack.tsv"
    printf '\t503\nACK\t\n' | diff -u - "$out/retry-quota-ack.tsv"
    tshark -r "$out/call/call.pcap" -Y "ip.src == 192.168.56.20 && sip.Method == \"INVITE\" && \
        udp contains \"X-Luminor-Inbound-Call-ID: $denied\"" -T fields -e sip.Call-ID > "$out/retry-quota-egress.txt"
    [[ ! -s $out/retry-quota-egress.txt ]]
    if [[ $codec_quota == 1 ]]; then
        python3 "$repo/lab/check-p2-codec-quota-pcap.py" "$out/call/call.pcap" "$denied" |
            tee "$out/retry-codec-quota.json"
    fi
    status_filter="($status_filter) && sip.Call-ID != \"$denied\""
fi
tshark -r "$out/call/call.pcap" -Y "(sip.Method == \"INVITE\" && ip.src == 192.168.56.20) || ($status_filter)" \
    -T fields -e ip.src -e ip.dst -e sip.Method -e sip.Status-Code > "$out/attempts.tsv"
python3 - "$out/attempts.tsv" "${LUMINOR_LAB_EXPECT_BLOCK:-0}" "$status" "$retries" "$exhaust" "$early" "$silent" "$caller_status" <<'PY'
from pathlib import Path
import sys

rows = list(dict.fromkeys(Path(sys.argv[1]).read_text().splitlines()))
status = sys.argv[3]
blocked = sys.argv[2] == '1' or status == '486' or sys.argv[6] == '1'
exhausted = sys.argv[5] == '1'
expected = ["192.168.56.20\t192.168.56.30\tINVITE\t", f"192.168.56.30\t192.168.56.20\t\t{status}"]
if sys.argv[7] == '1':
    expected.pop()
if sys.argv[4] == '2':
    expected += ["192.168.56.20\t192.168.56.32\tINVITE\t", "192.168.56.32\t192.168.56.20\t\t503"]
expected.append(f"192.168.56.20\t192.168.56.10\t\t{status}" if blocked else "192.168.56.20\t192.168.56.31\tINVITE\t")
if exhausted:
    expected += ["192.168.56.31\t192.168.56.20\t\t503", f"192.168.56.20\t192.168.56.10\t\t{sys.argv[8]}"]
if rows != expected:
    raise SystemExit(f'Unexpected failover sequence: {rows}')
if blocked:
    print(f'PASS: primary returned {status}, caller received {status}, and no alternate INVITE left OpenSIPS')
elif exhausted:
    print(f'PASS: caller received final {sys.argv[8]} after the last alternate failed')
elif sys.argv[7] == '1':
    print('PASS: a silent primary timed out before the alternate INVITE')
else:
    print(f'PASS: {status} retried only the configured alternates in order')
PY
fi
sha256sum "$out/call/call.pcap" > "$out/SHA256SUMS"
if [[ $routing_v2 == 1 && $call_exit == 0 ]]; then
    tshark -r "$out/call/call.pcap" -Y 'sip.Method == "INVITE" && !sip.to.tag' \
        -T fields -e ip.src -e sip.Call-ID -e frame.time_epoch -e sip.r-uri -e sip.from.addr > "$out/routing-v2-wire.tsv"
    python3 - "$compiler" "$out" "$wire_caller" "$dialed_number" <<'PY'
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

compiler, folder = map(Path, sys.argv[1:3])
rows = [row.split("\t") for row in (folder / "routing-v2-wire.tsv").read_text().splitlines()]
_, call_id, epoch, _, _ = next(row for row in rows if row[0] == "192.168.56.10")
instant = datetime.fromtimestamp(int(epoch.split(".")[0]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
profile = folder / "profile.json"
command = [sys.executable, "-I", str(compiler), str(profile), "--simulate-v2", "pbx", *sys.argv[3:],
           "--at", instant, "--call-id=" + call_id]
result = subprocess.check_output(command, text=True)
(folder / "routing-v2-decision.json").write_text(result)
decision = json.loads(result)
assert decision["profile_sha256"] == sha256(profile.read_bytes()).hexdigest()
assert decision["artifact_sha256"] == sha256((folder / "config" / "opensips.cfg").read_bytes()).hexdigest()
egress = list(dict.fromkeys((cid, uri, origin) for ip, cid, _, uri, origin in rows if ip == "192.168.56.20"))
assert all(cid != call_id for cid, _, _ in egress), egress
expected = [(attempt["uri"], attempt["from"][1:-1]) for attempt in decision["attempts"]]
assert [(uri, origin) for _, uri, origin in egress] == expected, (egress, expected)
print("PASS: compiled hash, Call-ID, instant, ordered Request-URIs and From match the V2 simulation")
PY
fi
tshark -r "$out/call/call.pcap" \
    -Y 'udp && ((ip.src == 192.168.56.10 && ip.dst == 192.168.56.31) || (ip.src == 192.168.56.31 && ip.dst == 192.168.56.10))' \
    -T fields -e ip.src -e ip.dst -e udp.dstport > "$out/direct-media.tsv"
if [[ -s $out/direct-media.tsv ]]; then
    printf 'FAIL: %s packets traveled directly between the lab endpoints\n' "$(wc -l < "$out/direct-media.tsv")" >&2
    exit 1
fi
if [[ $call_exit == 0 ]]; then
    if [[ $reinvite == answer-timeout ]]; then
        for ((i=0; i<24; i++)); do
            python3 "$repo/lab/rtpengine_ng.py" list > "$out/sessions-wait.json"
            if python3 -c 'import json, sys; sys.exit(bool(json.load(sys.stdin)["calls"]))' < "$out/sessions-wait.json"; then break; fi
            sleep .5
        done
    fi
    python3 "$repo/lab/rtpengine_ng.py" list > "$out/sessions-after.json"
    python3 - "$out/sessions-after.json" <<'PY'
import json
from pathlib import Path
import sys

if json.loads(Path(sys.argv[1]).read_text())["calls"] != []:
    raise SystemExit('FAIL: RTPengine retained a session after call teardown')
print('PASS: no RTPengine sessions after call teardown')
PY
fi
if [[ $transport == tcp ]]; then
    tshark -r "$out/call/call.pcap" -Y 'sip.Method == "INVITE" && tcp' -T fields -e ip.src -e ip.dst \
        | sort -u > "$out/tcp-legs.tsv"
    grep -Fx $'192.168.56.10\t192.168.56.20' "$out/tcp-legs.tsv"
    grep -Fx $'192.168.56.20\t192.168.56.30' "$out/tcp-legs.tsv"
    grep -Fx $'192.168.56.20\t192.168.56.31' "$out/tcp-legs.tsv"
    if [[ $retries == 2 ]]; then grep -Fx $'192.168.56.20\t192.168.56.32' "$out/tcp-legs.tsv"; fi
fi
if [[ $media == 1 && $call_exit == 0 ]]; then
    tshark -r "$out/call/call.pcap" -Y 'sip.Method == "INVITE" && sdp' \
        -T fields -e ip.src -e ip.dst -e sdp.media.format | sed 's/ITU-T G.711 PCMA,//g' > "$out/media-offers.tsv"
    grep -Fx $'192.168.56.10\t192.168.56.20\t8,9,101' "$out/media-offers.tsv"
    grep -Fx $'192.168.56.20\t192.168.56.30\t8' "$out/media-offers.tsv"
    if [[ $retries == 2 ]]; then grep -Fx $'192.168.56.20\t192.168.56.32\t8' "$out/media-offers.tsv"; fi
    grep -Fx $'192.168.56.20\t192.168.56.31\t8' "$out/media-offers.tsv"
fi
if [[ $hmr == 1 && $call_exit == 0 ]]; then
    tshark -r "$out/call/call.pcap" -Y "sip.Status-Code == $status && ip.dst == 192.168.56.10"         -T fields -e udp.payload | tr -d ':' | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))'         > "$out/final-response.sip"
    expected_hmr=busy
    if [[ $exhaust == 1 || $early == 1 ]]; then expected_hmr=exhausted; fi
    grep -Ei "^x-lab-final: $expected_hmr[[:space:]]*$" "$out/final-response.sip"
    if [[ $early == 1 ]]; then
        for endpoint in 10 30; do
            tshark -r "$out/call/call.pcap" -Y "sip.Status-Code == 180 && ip.addr == 192.168.56.$endpoint" \
                -T fields -e udp.payload | tr -d ':' | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' \
                > "$out/ringing-$endpoint.sip"
        done
        grep -Ei '^x-lab-ringing: alerting[[:space:]]*$' "$out/ringing-10.sip"
        if grep -Ei '^x-lab-ringing:' "$out/final-response.sip"; then exit 1; fi
        python3 "$compiler" "$out/profile.json" --simulate-response-headers pbx 7000 "$out/ringing-30.sip" \
            > "$out/ringing-preview.json"
        python3 - "$out/ringing-preview.json" <<'PY'
import json
from pathlib import Path
import sys

preview = json.loads(Path(sys.argv[1]).read_text())
assert preview["added"] == [{"header": "x-lab-ringing", "before": [], "after": ["alerting"], "rule": "ringing"}]
PY
    fi
    responder=192.168.56.30
    if [[ $exhaust == 1 ]]; then responder=192.168.56.31; fi
    tshark -r "$out/call/call.pcap" -Y "sip.Status-Code == $status && ip.src == $responder" \
        -T fields -e udp.payload | tr -d ':' | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' \
        > "$out/trunk-response.sip"
    python3 "$compiler" "$out/profile.json" --simulate-response-headers pbx 7000 "$out/trunk-response.sip" \
        > "$out/final-preview.json"
    python3 - "$out/final-preview.json" "$expected_hmr" <<'PY'
import json
from pathlib import Path
import sys

preview = json.loads(Path(sys.argv[1]).read_text())
assert len(preview["added"]) == 1
assert preview["added"][0]["header"] == "x-lab-final"
assert preview["added"][0]["after"] == [sys.argv[2]]
PY
fi
if [[ $status_map == 1 && $call_exit == 0 ]]; then
    tshark -r "$out/call/call.pcap" -Y 'sip.Status-Code == 503 && ip.src == 192.168.56.31' \
        -T fields -e udp.payload | tr -d ':' | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' \
        > "$out/trunk-response.sip"
    python3 "$compiler" "$out/profile.json" --simulate-response-headers pbx 7000 "$out/trunk-response.sip" \
        > "$out/final-preview.json"
    python3 - "$out/final-preview.json" <<'PY'
import json
from pathlib import Path
import sys

preview = json.loads(Path(sys.argv[1]).read_text())
assert preview["status_mapping"] == {"before": 503, "after": 502}
assert preview["result"].startswith("SIP/2.0 502 Bad Gateway\r\n")
PY
fi
if [[ $uri_params == 1 && $call_exit == 0 ]]; then
    tshark -r "$out/call/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
        -T fields -e ip.dst -e sip.r-uri > "$out/uri-parameters.txt"
    octets=(30 31)
    if [[ $retries == 2 ]]; then octets+=(32); fi
    expected_number=7000
    if [[ $replace_prefix == 1 || $regex_replace == 1 ]]; then expected_number=5500; fi
    if [[ $e164 == 1 ]]; then expected_number=+551132451234; fi
    python3 - "$out/simulation.json" "$expected_number" <<'PY'
import json
from pathlib import Path
import sys

assert json.loads(Path(sys.argv[1]).read_text())["normalized_number"] == sys.argv[2]
PY
    for octet in "${octets[@]}"; do
        address=192.168.56.$octet
        host=$address
        if [[ $domain == 1 ]]; then host=voice.example.invalid; fi
        grep -Fx "$address"$'\t'"sip:$expected_number@$host:5060;user=phone;x-screened" "$out/uri-parameters.txt"
    done
fi
if [[ $disabled == 1 && $call_exit == 0 ]]; then
    if grep -F '192.168.56.32' "$out/attempts.tsv"; then exit 1; fi
    python3 - "$out/simulation.json" <<'PY'
import json
from pathlib import Path
import sys

group = json.loads(Path(sys.argv[1]).read_text())["selected"]["group"]
assert group["disabled_members"] == ["maintenance"]
assert group["failover"]["trunks"] == ["operator_b"]
print("PASS: maintenance trunk excluded from simulation and captured failover")
PY
fi
if [[ $check_context_clear == 1 && $call_exit == 0 ]]; then
    grep -F 'setting PV failed' "$out/engines/opensips.log" > "$out/rtp-context-clear-errors.log" || [[ $? == 1 ]]
    if [[ -s $out/rtp-context-clear-errors.log ]]; then
        cat "$out/rtp-context-clear-errors.log" >&2
        exit 1
    fi
    printf '%s\n' 'PASS: no pseudo-variable assignment errors in the RTP relay scenario'
fi
exit "$call_exit"
