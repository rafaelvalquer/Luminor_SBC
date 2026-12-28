#!/bin/bash
# Tradução de um endereço RTPengine anunciado em um guest QEMU descartável.
set -euo pipefail
umask 077
[[ $(systemd-detect-virt --vm) == qemu && $(cat /proc/1/comm) == systemd ]]
[[ $(cat /etc/luminor-cli-vm-fixture) == luminor-cli-v2 && $(ip -o link show | wc -l) == 1 ]]
ip -o link show dev lo >/dev/null
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
router=luminor-cli-nat-router
client=luminor-cli-nat-client
[[ ! -e /run/netns/$router && ! -e /run/netns/$client ]]
work=$(mktemp -d)
router_created=no
client_created=no
relay_pid=
inside_pid=
outside_pid=
cleanup() {
    local result=$?
    for pid in "$inside_pid" "$outside_pid" "$relay_pid"; do
        if [[ -n $pid ]]; then kill -TERM "$pid" 2>/dev/null || :; wait "$pid" 2>/dev/null || :; fi
    done
    if ((result)); then
        for log in "$work"/*.log; do [[ ! -f $log ]] || tail -18 "$log"; done
    fi
    if [[ $client_created == yes ]]; then ip netns del "$client" || result=1; fi
    if [[ $router_created == yes ]]; then ip netns del "$router" || result=1; fi
    systemctl start luminor-sbc-media.service || result=1
    rm -rf -- "$work"
    exit "$result"
}
trap cleanup EXIT
systemctl stop luminor-sbc-media.service

ip netns add "$router"
router_created=yes
ip netns add "$client"
client_created=yes
router_net=(ip netns exec "$router")
client_net=(ip netns exec "$client")
ip link add cli-nat-lan type veth peer name cli-router-lan netns "$router"
"${router_net[@]}" ip link add cli-router-wan type veth peer name cli-client-wan netns "$client"

ip addr add 192.0.2.20/24 dev cli-nat-lan
ip link set cli-nat-lan up
ip route add 198.51.100.0/24 via 192.0.2.1 dev cli-nat-lan
"${router_net[@]}" ip addr add 192.0.2.1/24 dev cli-router-lan
"${router_net[@]}" ip addr add 198.51.100.1/24 dev cli-router-wan
"${router_net[@]}" ip addr add 198.51.100.20/32 dev cli-router-wan
"${router_net[@]}" ip link set cli-router-lan up
"${router_net[@]}" ip link set cli-router-wan up
"${router_net[@]}" sysctl -qw net.ipv4.ip_forward=1
"${client_net[@]}" ip addr add 198.51.100.30/24 dev cli-client-wan
"${client_net[@]}" ip addr add 198.51.100.31/24 dev cli-client-wan
"${client_net[@]}" ip link set cli-client-wan up

"${router_net[@]}" nft -f - <<'RULES'
table ip luminor_cli_advertised {
    chain inbound {
        type nat hook prerouting priority dstnat;
        iifname "cli-router-wan" ip saddr { 198.51.100.30, 198.51.100.31 } ip daddr 198.51.100.20             udp sport { 21000, 22000 } udp dport 31200-31299 dnat to 192.0.2.20
    }
    chain outbound {
        type nat hook postrouting priority srcnat;
        oifname "cli-router-wan" ip saddr 192.0.2.20 ip daddr { 198.51.100.30, 198.51.100.31 }             udp sport 31200-31299 udp dport { 21000, 22000 } snat to 198.51.100.20
    }
    chain transit {
        type filter hook forward priority filter; policy drop;
        iifname "cli-router-wan" oifname "cli-router-lan" ip saddr { 198.51.100.30, 198.51.100.31 }             ip daddr 192.0.2.20 udp sport { 21000, 22000 } udp dport 31200-31299 accept
        iifname "cli-router-lan" oifname "cli-router-wan" ip saddr 192.0.2.20             ip daddr { 198.51.100.30, 198.51.100.31 } udp sport 31200-31299 udp dport { 21000, 22000 } accept
    }
}
RULES
for side in "$router" "$client"; do
    [[ -z $(ip -n "$side" -4 route show default) && -z $(ip -n "$side" -6 route show default) ]]
done
cat >"$work/rtpengine.conf" <<'INI'
[rtpengine]
interface = wan/192.0.2.20!198.51.100.20
listen-ng = 127.0.0.1:2223
port-min = 31200
port-max = 31299
delete-delay = 0
endpoint-learning = immediate
INI
/usr/bin/rtpengine --config-file="$work/rtpengine.conf" --foreground --log-stderr --table=-1     --nftables-chain= --pidfile="$work/relay.pid" >"$work/relay.log" 2>&1 &
relay_pid=$!
tcpdump -ni cli-nat-lan --immediate-mode -U -w "$work/inside.pcap" 'udp and portrange 31200-31299'     >"$work/inside.log" 2>&1 &
inside_pid=$!
"${client_net[@]}" tcpdump -ni cli-client-wan --immediate-mode -U -w "$work/outside.pcap" 'udp and portrange 31200-31299'     >"$work/outside.log" 2>&1 &
outside_pid=$!
for ((i=0; i<30; i++)); do
    if grep -q 'listening on' "$work/inside.log" && grep -q 'listening on' "$work/outside.log"; then break; fi
    sleep .1
done
for side in inside outside; do grep -q 'listening on' "$work/$side.log"; done
python3 /opt/luminor-cli-vm/verify-vm-media-nat.py "$work" "/run/netns/$client"
kill -TERM "$inside_pid" "$outside_pid"
wait "$inside_pid"
wait "$outside_pid"
inside_pid=
outside_pid=
for side in inside outside; do
    address=192.0.2.20
    [[ $side == inside ]] || address=198.51.100.20
    for i in 30 31; do
        peer="198.51.100.$i"
        inbound=$(tshark -n -r "$work/$side.pcap" -Y "ip.src == $peer && ip.dst == $address" -T fields -e frame.number | wc -l)
        outbound=$(tshark -n -r "$work/$side.pcap" -Y "ip.src == $address && ip.dst == $peer" -T fields -e frame.number | wc -l)
        [[ $inbound -eq 60 && $outbound -eq 60 ]]
    done
done
(cd "$work" && sha256sum inside.pcap outside.pcap)
echo 'PASS NAT: 60 pacotes em cada direção e perna, tradução conferida nos dois lados'
