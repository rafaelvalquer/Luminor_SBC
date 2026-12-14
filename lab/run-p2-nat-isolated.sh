#!/usr/bin/env bash
# Exercise an anchored SIP/RTP call across source NAT in three private network namespaces.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new evidence directory}")
mode=${2:-rtp}
reinvite=${LUMINOR_LAB_SDES_REINVITE:-0}
expected_media=${LUMINOR_LAB_EXPECT_MEDIA_MODE:-USERSPACE}
case $mode in rtp|sdes-ingress|sdes-both) ;; *) exit 2 ;; esac
case $expected_media in USERSPACE|KERNEL) ;; *) exit 2 ;; esac
if [[ $reinvite != 0 ]]; then
    [[ $mode != rtp && ( $reinvite == compatible-change || $reinvite == reverse || $reinvite == reverse-change ||
        $reinvite == reverse-flow-closed ) ]] || exit 2
fi
if [[ ${3:-} != --inside ]]; then
    exec unshare --mount --propagation private --mount-proc --net -- "$BASH" "$0" "$out" "$mode" --inside
fi
namespace=$(readlink /proc/self/ns/net)
[[ $namespace != "$(readlink /proc/1/ns/net)" && $(ip -o link show | wc -l) == 1 ]]

gateway=192.168.56.10
sbc=192.168.56.20
uas=192.168.56.30
lan_gateway=10.61.0.1
uac=10.61.0.2
nft=${LUMINOR_LAB_NFT:-nft}
modules=${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}
scenarios=$repo/lab/sipp
mkdir -- "$out"
cd -- "$out"

pids=()
cleanup() {
    if ((${#pids[@]})); then
        kill -TERM "${pids[@]}" 2>/dev/null || true
        wait "${pids[@]}" 2>/dev/null || true
    fi
}
trap cleanup EXIT
unshare --net -- sleep infinity & router=$!; pids+=("$router")
unshare --net -- sleep infinity & client=$!; pids+=("$client")
for pid in "$router" "$client"; do
    for ((attempt=0; attempt<20; attempt++)); do
        kill -0 "$pid"
        [[ $(readlink "/proc/$pid/ns/net") != "$namespace" ]] && break
        sleep .05
    done
    [[ $(readlink "/proc/$pid/ns/net") != "$namespace" ]]
done
[[ $(readlink "/proc/$router/ns/net") != "$(readlink "/proc/$client/ns/net")" ]]
router_net=(nsenter --target "$router" --net --)
client_net=(nsenter --target "$client" --net --)
ip link add sbc-wan type veth peer name nat-wan netns "$router"
"${router_net[@]}" ip link add nat-lan type veth peer name pbx-lan netns "$client"
ip link set lo up
ip addr add "$sbc/24" dev sbc-wan
ip addr add "$uas/32" dev lo
ip link set sbc-wan up
"${router_net[@]}" ip addr add "$gateway/24" dev nat-wan
"${router_net[@]}" ip addr add "$lan_gateway/24" dev nat-lan
"${router_net[@]}" ip link set nat-wan up
"${router_net[@]}" ip link set nat-lan up
"${client_net[@]}" ip addr add "$uac/24" dev pbx-lan
"${client_net[@]}" ip link set pbx-lan up
"${client_net[@]}" ip route add "$sbc/32" via "$lan_gateway"
"${router_net[@]}" sysctl -qw net.ipv4.ip_forward=1
for prefix in '' router client; do
    case $prefix in
        router) routes=$("${router_net[@]}" ip route show default) ;;
        client) routes=$("${client_net[@]}" ip route show default) ;;
        *) routes=$(ip route show default) ;;
    esac
    [[ -z $routes ]]
done
"${router_net[@]}" "$nft" -f - <<RULES
table ip luminor_lab_nat {
    chain forward {
        type filter hook forward priority filter; policy drop;
        ct state established accept
        iifname "nat-lan" oifname "nat-wan" ip saddr $uac ip daddr $sbc udp dport { 5060, 20000-20199 } accept
        iifname "nat-lan" oifname "nat-wan" ip saddr $uac ip daddr $sbc tcp dport 5061 accept
    }
    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 21000 snat to $gateway:41000
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 21010 snat to $gateway:41010
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 5060 snat to $gateway:5060
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 5062 snat to $gateway:5062
        oifname "nat-wan" ip saddr $uac ip daddr $sbc tcp dport 5061 snat to $gateway
    }
}
RULES
"${router_net[@]}" "$nft" list table ip luminor_lab_nat > router-rules.txt

render_options=()
if [[ $reinvite == reverse-flow-closed ]]; then render_options=(--rtp-timeout 5 --silent-timeout 5); fi
python3 "$repo/lab/render-p0.py" --uac "$gateway" --sbc "$sbc" --uas "$uas" --out config "${render_options[@]}"
profile=$repo/engines/opensips/templates/p1-trunks.example.json
if [[ $mode != rtp ]]; then
    mkdir pki
    bash "$repo/lab/generate-tls-lab-pki.sh" pki P2-NAT-Lab sbc uac uas > pki.log 2>&1
    python3 - "$profile" "$mode" <<'PY'
import json
from pathlib import Path
import sys

profile = json.loads(Path(sys.argv[1]).read_text())
for trunk in profile["trunks"]:
    trunk.update(transport="tls", port=5061)
    if trunk["direction"] == "inbound":
        trunk["reuse_tls_flow"] = True
pki = Path("pki").resolve()
profile["tls"] = {
    "certificate": str(pki / "sbc.pem"), "private_key": str(pki / "sbc-key.pem"),
    "ingress_ca": str(pki / "ca.pem"), "egress_ca": str(pki / "ca.pem"),
}
callee = "sdes" if sys.argv[2] == "sdes-both" else "rtp"
profile["media_profiles"] = {"secure": {"caller": "sdes", "callee": callee, "allowed_codecs": ["PCMA"]}}
profile["routes"][0]["media_profile"] = "secure"
Path("profile.json").write_text(json.dumps(profile))
PY
    profile=profile.json
fi
python3 "$repo/engines/opensips/compile-trunks.py" "$profile" --out compiled.cfg
mv compiled.cfg config/opensips.cfg
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir config --module-dir "$modules" --logs engines > launcher.log 2>&1 &
engine=$!; pids+=("$engine")
for ((attempt=0; attempt<60; attempt++)); do
    grep -q 'Listeners available' launcher.log && break
    kill -0 "$engine"
    sleep .25
done
grep 'Listeners available' launcher.log
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
capture_filter=udp
if [[ $mode != rtp ]]; then capture_filter='udp or tcp port 5061'; fi
tcpdump --immediate-mode -B 4096 -ni any -U -s0 -w sbc.pcap "$capture_filter" > sbc-capture.log 2>&1 &
sbc_capture=$!; pids+=("$sbc_capture")
"${client_net[@]}" tcpdump --immediate-mode -B 4096 -ni pbx-lan -U -s0 -w client.pcap "$capture_filter" > client-capture.log 2>&1 &
client_capture=$!; pids+=("$client_capture")
for ((attempt=0; attempt<30; attempt++)); do
    if grep -q 'listening on' sbc-capture.log && grep -q 'listening on' client-capture.log; then break; fi
    kill -0 "$sbc_capture" "$client_capture"
    sleep .1
done
grep -q 'listening on' sbc-capture.log
grep -q 'listening on' client-capture.log
if [[ $mode == rtp ]]; then
    "${client_net[@]}" python3 - "$uac" "$sbc" <<'PY' | tee acl-port.txt
import socket
import sys

uac, sbc = sys.argv[1:]
options = "\r\n".join([
    f"OPTIONS sip:{sbc} SIP/2.0",
    f"Via: SIP/2.0/UDP {uac}:5062;branch=z9hG4bK-nat-acl;rport",
    f"From: <sip:6000@{uac}>;tag=nat-acl",
    f"To: <sip:{sbc}>",
    "Call-ID: nat-acl@luminor.invalid",
    "CSeq: 1 OPTIONS",
    "Max-Forwards: 70",
    "Content-Length: 0",
    "", "",
])
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
    peer.settimeout(3)
    peer.bind((uac, 5062))
    peer.connect((sbc, 5060))
    peer.sendall(options.encode("ascii"))
    response = peer.recv(4096).split(b"\r\n", 1)[0]
    assert response.startswith(b"SIP/2.0 403 "), response
    print("PASS: the authorized NAT address was denied on the unconfigured SIP source port")
PY
    sed '/<nop><action><exec rtp_stream=/i\  <pause milliseconds="650"/>' "$scenarios/p0-uas.xml" > uas.xml
    sipp -sf uas.xml -i "$uas" -p 5060 -mi "$uas" -min_rtp_port 22000 -max_rtp_port 22001 \
        -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > uas.log 2>&1 &
    called=$!; pids+=("$called")
    sleep .5
    "${client_net[@]}" sipp "$sbc:5060" -sf "$scenarios/p0-uac.xml" -i "$uac" -p 5060 -mi "$uac" \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > uac.log 2>&1 &
    calling=$!; pids+=("$calling")
else
    "${client_net[@]}" python3 - "$sbc" <<'PY' | tee acl-cert.txt
import socket
import ssl
import sys

context = ssl.create_default_context(cafile="pki/ca.pem")
try:
    with socket.create_connection((sys.argv[1], 5061), timeout=3) as raw:
        with context.wrap_socket(raw, server_hostname="sbc") as endpoint:
            endpoint.recv(4096)
except ssl.SSLError as error:
    assert error.reason in {"TLSV13_ALERT_CERTIFICATE_REQUIRED", "SSLV3_ALERT_HANDSHAKE_FAILURE"}, error
    print("PASS: TLS connection without a client certificate was rejected behind NAT")
else:
    raise RuntimeError("expected rejection without a client certificate")
PY
    tls_options=(--tls-dir pki)
    if [[ $reinvite != 0 ]]; then tls_options+=(--reinvite "$reinvite"); fi
    answer_mode=secure
    if [[ $mode == sdes-ingress ]]; then answer_mode=rtp; fi
    python3 -u "$scenarios/sdes-uas.py" "$uas" 5061 "$sbc" --answer-mode "$answer_mode" \
        --media-delay .65 "${tls_options[@]}" > uas.log 2>&1 &
    called=$!; pids+=("$called")
    sleep .5
    "${client_net[@]}" python3 -u "$scenarios/sdes-uas.py" "$uac" 5061 "$sbc" --caller \
        "${tls_options[@]}" > uac.log 2>&1 &
    calling=$!; pids+=("$calling")
fi
sleep 3.5
python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json
call_id=$(python3 -c 'import json, sys; call, = json.load(sys.stdin)["calls"]; print(call)' < sessions-active.json)
python3 "$repo/lab/rtpengine_ng.py" query "$call_id" > streams-active.json
python3 - "$expected_media" <<'PY'
import json
from pathlib import Path
import sys

streams = [stream for stream in json.loads(Path("streams-active.json").read_text())["streams"] if stream["rtp"]]
mode = sys.argv[1]
evidence = {"KERNEL", "MIXED"} if mode == "KERNEL" else {"USERSPACE"}
assert len(streams) == 2 and all(stream["forwarding"] in evidence for stream in streams), streams
print(f"PASS: both active RTP streams have {mode} forwarding evidence")
PY
wait "$calling"
wait "$called"
kill -TERM "$sbc_capture" "$client_capture"
wait "$sbc_capture" "$client_capture"
if [[ $reinvite == reverse-flow-closed ]]; then
    for ((attempt=0; attempt<24; attempt++)); do
        python3 "$repo/lab/rtpengine_ng.py" list > sessions-wait.json
        if python3 -c 'import json, sys; sys.exit(bool(json.load(sys.stdin)["calls"]))' < sessions-wait.json; then break; fi
        sleep .5
    done
fi
python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json
python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json

if [[ $mode == rtp ]]; then
    python3 "$scenarios/check-sip-dialogs.py" sbc.pcap --uac "$gateway" | tee dialogs.txt
    offer_filter="sip.Method == \"INVITE\" && ip.src == $gateway && sdp.connection_info.address == \"$uac\""
else
    grep -E '^TLS: TLSv1\.[23] ' uac.log uas.log
    incoming=$(awk '/^Call-ID:/ {print $2}' uac.log)
    outgoing=$(awk '/^Call-ID:/ {print $2}' uas.log)
    [[ -n $incoming && $outgoing == B2B.* && $incoming != "$outgoing" ]]
    printf 'PASS: distinct TLS dialogs %s and %s\n' "$incoming" "$outgoing" | tee dialogs.txt
    offer_filter="udp.dstport == 2223 && udp contains \"c=IN IP4 $uac\" && udp contains \"m=audio 21000 RTP/SAVP\""
fi
tshark -r sbc.pcap -Y "$offer_filter" -T fields -e frame.number > private-offer.txt
test -s private-offer.txt
tshark -r sbc.pcap -Y "udp.srcport == 41000 && ip.src == $gateway && ip.dst == $sbc" \
    -T fields -e frame.number > translated-outgoing.txt
expected=200
if [[ $reinvite == reverse ]]; then expected=400; fi
[[ $(wc -l < translated-outgoing.txt) == "$expected" ]]
if [[ $mode == rtp ]]; then
    python3 "$scenarios/extract-pcma.py" sbc.pcap returned-wan.wav --endpoint "$gateway" --port 41000
    python3 "$scenarios/extract-pcma.py" client.pcap received-uac.wav --endpoint "$uac" --port 21000 | tee extract-uac.txt
    python3 "$scenarios/extract-pcma.py" sbc.pcap received-uas.wav --endpoint "$uas" --port 22000 | tee extract-uas.txt
    for peer in uac uas; do grep -F '200 packets, 0 duplicates, 0 missing samples' "extract-$peer.txt"; done
else
    grep -Fx 'PASS: authenticated and decrypted 200 PCMA packets over SRTP' uac.log
    for peer in uac uas; do
        ffmpeg -v error -f alaw -ar 8000 -ac 1 -i "received-$peer.alaw" "received-$peer.wav"
        if [[ $reinvite != 0 && $reinvite != reverse-flow-closed ]]; then
            ffmpeg -v error -f alaw -ar 8000 -ac 1 -i "received-$peer-reinvite.alaw" "received-$peer-reinvite.wav"
        fi
    done
    ports=(41000)
    if [[ $reinvite == *-change ]]; then ports+=(41010); fi
    for port in "${ports[@]}"; do
        tshark -r sbc.pcap -Y "ip.src == $sbc && ip.dst == $gateway && udp.dstport == $port && udp.length == 190" \
            -T fields -e frame.number > "returned-$port.txt"
        expected=200
        if [[ $reinvite == reverse ]]; then expected=400; fi
        [[ $(wc -l < "returned-$port.txt") == "$expected" ]]
    done
    if [[ $reinvite == reverse-flow-closed ]]; then
        grep -Fx 'PASS: alternate TLS connection rejected the dialog and received no fallback request' uac.log
        grep -Fx 'PASS: destination acknowledged 503 without SDP after the pinned TLS flow closed' uas.log
        [[ $(wc -l < private-offer.txt) == 1 ]]
    elif [[ $reinvite != 0 ]]; then
        python3 "$scenarios/check-pcma-tones.py" received-uac-reinvite.wav received-uas-reinvite.wav | tee tones-reinvite.txt
    fi
fi
python3 "$scenarios/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
sha256sum sbc.pcap client.pcap > SHA256SUMS
