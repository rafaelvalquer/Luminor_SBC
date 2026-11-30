#!/usr/bin/env bash
# Exercise an anchored SIP/RTP call across source NAT in three private network namespaces.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new evidence directory}")
if [[ ${2:-} != --inside ]]; then
    exec unshare --mount --propagation private --mount-proc --net -- "$BASH" "$0" "$out" --inside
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
    }
    chain postrouting {
        type nat hook postrouting priority srcnat; policy accept;
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 21000 snat to $gateway:41000
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 5060 snat to $gateway:5060
        oifname "nat-wan" ip saddr $uac ip daddr $sbc udp sport 5062 snat to $gateway:5062
    }
}
RULES
"${router_net[@]}" "$nft" list table ip luminor_lab_nat > router-rules.txt

python3 "$repo/lab/render-p0.py" --uac "$gateway" --sbc "$sbc" --uas "$uas" --out config
python3 "$repo/engines/opensips/compile-trunks.py" "$repo/engines/opensips/templates/p1-trunks.example.json" --out compiled.cfg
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
sed '/<nop><action><exec rtp_stream=/i\  <pause milliseconds="650"/>' "$scenarios/p0-uas.xml" > uas.xml
tcpdump --immediate-mode -ni any -U -s0 -w sbc.pcap udp > sbc-capture.log 2>&1 &
sbc_capture=$!; pids+=("$sbc_capture")
"${client_net[@]}" tcpdump --immediate-mode -ni pbx-lan -U -s0 -w client.pcap udp > client-capture.log 2>&1 &
client_capture=$!; pids+=("$client_capture")
for ((attempt=0; attempt<30; attempt++)); do
    if grep -q 'listening on' sbc-capture.log && grep -q 'listening on' client-capture.log; then break; fi
    kill -0 "$sbc_capture" "$client_capture"
    sleep .1
done
grep -q 'listening on' sbc-capture.log
grep -q 'listening on' client-capture.log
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
sipp -sf uas.xml -i "$uas" -p 5060 -mi "$uas" -min_rtp_port 22000 -max_rtp_port 22001 \
    -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > uas.log 2>&1 &
called=$!; pids+=("$called")
sleep .5
"${client_net[@]}" sipp "$sbc:5060" -sf "$scenarios/p0-uac.xml" -i "$uac" -p 5060 -mi "$uac" \
    -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -timeout 20s -timeout_error > uac.log 2>&1 &
calling=$!; pids+=("$calling")
sleep 3.5
python3 "$repo/lab/rtpengine_ng.py" list > sessions-active.json
call_id=$(python3 -c 'import json, sys; call, = json.load(sys.stdin)["calls"]; print(call)' < sessions-active.json)
python3 "$repo/lab/rtpengine_ng.py" query "$call_id" > streams-active.json
python3 - <<'PY'
import json
from pathlib import Path

streams = [stream for stream in json.loads(Path("streams-active.json").read_text())["streams"] if stream["rtp"]]
assert len(streams) == 2 and all(stream["kernelized"] is False and stream["packets"] > 0 for stream in streams), streams
print("PASS: both active RTP streams are forwarding in userspace")
PY
wait "$calling"
wait "$called"
kill -TERM "$sbc_capture" "$client_capture"
wait "$sbc_capture" "$client_capture"
python3 "$repo/lab/rtpengine_ng.py" list > sessions-after.json
python3 -c 'import json, sys; assert not json.load(sys.stdin)["calls"]' < sessions-after.json

python3 "$scenarios/check-sip-dialogs.py" sbc.pcap --uac "$gateway" | tee dialogs.txt
tshark -r sbc.pcap -Y "sip.Method == \"INVITE\" && ip.src == $gateway && sdp.connection_info.address == \"$uac\"" \
    -T fields -e frame.number > private-offer.txt
test -s private-offer.txt
tshark -r sbc.pcap -Y "udp.srcport == 41000 && ip.src == $gateway && ip.dst == $sbc" \
    -T fields -e frame.number > translated-outgoing.txt
[[ $(wc -l < translated-outgoing.txt) == 200 ]]
python3 "$scenarios/extract-pcma.py" sbc.pcap returned-wan.wav --endpoint "$gateway" --port 41000
python3 "$scenarios/extract-pcma.py" client.pcap received-uac.wav --endpoint "$uac" --port 21000 | tee extract-uac.txt
python3 "$scenarios/extract-pcma.py" sbc.pcap received-uas.wav --endpoint "$uas" --port 22000 | tee extract-uas.txt
for peer in uac uas; do grep -F '200 packets, 0 duplicates, 0 missing samples' "extract-$peer.txt"; done
python3 "$scenarios/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
sha256sum sbc.pcap client.pcap > SHA256SUMS
