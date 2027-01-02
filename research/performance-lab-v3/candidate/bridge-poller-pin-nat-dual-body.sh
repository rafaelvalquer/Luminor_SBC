# Appended only after the P2 fixture creates its three isolated namespaces.
[[ $namespace != "$(readlink /proc/1/ns/net)" && $LUMINOR_NAT_DUAL == 1 ]]
uas_b=192.168.56.31
ip addr add "$uas_b/32" dev lo
python3 "$repo/lab/render-p0.py" --uac "$gateway" --sbc "$sbc" --uas "$uas" --out config
python3 -B "$LUMINOR_NAT_HELPER" --prepare-dual "$repo" config
python3 -u "$LUMINOR_NAT_HELPER" "$repo" --config-dir config --module-dir "$modules" --logs engines     > launcher.log 2>&1 &
engine=$!; pids+=("$engine")
for ((attempt=0; attempt<60; attempt++)); do
    grep -q 'Listeners available' launcher.log && break
    kill -0 "$engine"
    sleep .25
done
grep 'Listeners available' launcher.log

uas_ips=("$uas" "$uas_b")
gateways=("$gateway" "$gateway_b")
ua_tones=(440 520)
trunk_tones=(880 1040)
for lane in 0 1; do
    mkdir "lane-$lane"
    ffmpeg -v error -f lavfi -i "sine=frequency=${ua_tones[lane]}:sample_rate=8000:duration=4"         -ac 1 -f alaw "lane-$lane/uac.alaw"
    ffmpeg -v error -f lavfi -i "sine=frequency=${trunk_tones[lane]}:sample_rate=8000:duration=4"         -ac 1 -f alaw "lane-$lane/uas.alaw"
    sed '/<nop><action><exec rtp_stream=/i  <pause milliseconds="650"/>' "$scenarios/p0-uas.xml" > "lane-$lane/uas.xml"
    uac_edits=(-e "s/sip:7000@/sip:$((7000 + lane))@/g")
    if [[ $lane == 1 && $LUMINOR_NAT_RPORT == 1 ]]; then
        uac_edits+=(-e '/^Via:/s/;branch=\[branch\]/;branch=[branch];rport/')
    fi
    sed "${uac_edits[@]}" "$scenarios/p0-uac.xml" > "lane-$lane/uac.xml"
done
tcpdump --immediate-mode -B 4096 -ni any -U -s0 -w sbc.pcap udp > sbc-capture.log 2>&1 &
sbc_capture=$!; pids+=("$sbc_capture")
"${client_net[@]}" tcpdump --immediate-mode -B 4096 -ni pbx-lan -U -s0 -w client.pcap udp > client-capture.log 2>&1 &
client_capture=$!; pids+=("$client_capture")
for ((attempt=0; attempt<30; attempt++)); do
    if grep -q 'listening on' sbc-capture.log client-capture.log 2>/dev/null &&
       grep -q 'listening on' sbc-capture.log && grep -q 'listening on' client-capture.log; then break; fi
    kill -0 "$sbc_capture" "$client_capture"
    sleep .1
done
grep -q 'listening on' sbc-capture.log
grep -q 'listening on' client-capture.log

endpoints=()
for lane in 0 1; do
    (
        cd "lane-$lane"
        exec sipp -sf uas.xml -i "${uas_ips[lane]}" -p 5060 -mi "${uas_ips[lane]}"             -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -timeout 20s -timeout_error
    ) > "lane-$lane/uas.log" 2>&1 &
    pids+=("$!"); endpoints+=("$!")
done
sleep .5
for lane in 0 1; do
    media_port=$((21000 + 10 * lane))
    (
        cd "lane-$lane"
        exec "${client_net[@]}" sipp "$sbc:5060" -sf uac.xml -i "$uac" -p "$((5060 + 4 * lane))" -mi "$uac"             -min_rtp_port "$media_port" -max_rtp_port "$((media_port + 1))" -m 1 -l 1 -timeout 20s -timeout_error
    ) > "lane-$lane/uac.log" 2>&1 &
    pids+=("$!"); endpoints+=("$!")
done
sleep 3
python3 -B "$LUMINOR_NAT_HELPER" --inventory "$repo" active sessions-active.json
for endpoint in "${endpoints[@]}"; do wait "$endpoint"; done
python3 -B "$LUMINOR_NAT_HELPER" --inventory "$repo" drained sessions-after.json
kill -TERM "$sbc_capture" "$client_capture"
wait "$sbc_capture" "$client_capture"
sha256sum sbc.pcap client.pcap > SHA256SUMS
if [[ $LUMINOR_NAT_RPORT == 1 ]]; then
    ok='sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && sip.Via.rport == "5060"'
    tshark -nr sbc.pcap -Y "$ok && ip.dst == $gateway_b && udp.dstport == 5060" \
        -T fields -e frame.number > rport-wan-response.txt
    tshark -nr client.pcap -Y "$ok && ip.dst == $uac && udp.dstport == 5064" \
        -T fields -e frame.number > rport-client-response.txt
    [[ -s rport-wan-response.txt && -s rport-client-response.txt ]]
fi

for lane in 0 1; do
    dir=lane-$lane
    gateway_lane=${gateways[lane]}
    uas_lane=${uas_ips[lane]}
    media_port=$((21000 + 10 * lane))
    translated=$((41000 + 10 * lane))
    python3 "$scenarios/check-sip-dialogs.py" sbc.pcap --uac "$gateway_lane" --uas "$uas_lane" > "$dir/dialogs.txt"
    tshark -nr sbc.pcap -Y "sip.Method == \"INVITE\" && ip.src == $gateway_lane && sdp.connection_info.address == \"$uac\""         -T fields -e frame.number > "$dir/private-offer.txt"
    [[ -s $dir/private-offer.txt ]]
    tshark -nr sbc.pcap -Y "udp.srcport == $translated && ip.src == $gateway_lane && ip.dst == $sbc"         -T fields -e frame.number > "$dir/translated-outgoing.txt"
    [[ $(wc -l < "$dir/translated-outgoing.txt") == 200 ]]
    python3 "$scenarios/extract-pcma.py" client.pcap "$dir/received-uac.wav" --endpoint "$uac" --port "$media_port" |
        tee "$dir/extract-uac.txt"
    python3 "$scenarios/extract-pcma.py" sbc.pcap "$dir/received-uas.wav" --endpoint "$uas_lane" --port 22000 |
        tee "$dir/extract-uas.txt"
    for endpoint in uac uas; do
        grep -Fq '200 packets, 0 duplicates, 0 missing samples' "$dir/extract-$endpoint.txt"
    done
    python3 -B - "$scenarios/check-pcma-tones.py" "$dir" "${trunk_tones[lane]}" "${ua_tones[lane]}" <<'PY' |
import runpy
import sys
check = runpy.run_path(sys.argv[1])["verify"]
for peer, freq in zip(("uac", "uas"), map(int, sys.argv[3:]), strict=True):
    print(f"{peer}: PASS {check(f'{sys.argv[2]}/received-{peer}.wav', freq)}")
PY
        tee "$dir/tones.txt"
done
