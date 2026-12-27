#!/usr/bin/env bash
# Run one PCMA call through an already-started isolated OpenSIPS.
set -euo pipefail
if [[ ${LUMINOR_LAB_INSTALLED_OFFLINE:-0} == 1 ]]; then
    [[ $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
else
    [[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
fi
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
sbc=${2:-172.26.2.110}
number=${3:-7000}
uas=${4:-192.168.56.30}
uac=${LUMINOR_LAB_UAC_IP:-192.168.56.10}
transport=${LUMINOR_LAB_SIP_TRANSPORT:-udp}
call_timeout=${LUMINOR_LAB_CALL_TIMEOUT_SECONDS:-30}
[[ $call_timeout =~ ^[1-9][0-9]?$ ]]
[[ $uac == 192.168.56.10 || ( $uac == 192.168.56.41 && $transport == udp ) ]]
sipp_transport=()
capture_filter=udp
sip_port=5060
callee_port=5060
if [[ $transport == tcp ]]; then
    sipp_transport=(-t t1)
    capture_filter='udp or tcp port 5060'
elif [[ $transport == tls ]]; then
    sipp_transport=(-t t1)
    sip_port=5070
    callee_port=5071
    capture_filter='udp or tcp port 5061'
    if [[ ${LUMINOR_LAB_CAPTURE_TLS_FIXTURE_SIP:-0} == 1 ]]; then
        capture_filter+=' or tcp port 5070 or tcp port 5071'
    fi
else
    [[ $transport == udp ]]
fi
[[ $sbc == 172.26.2.110 || $sbc == 192.168.56.20 ]]
[[ $uas == 192.168.56.30 || $uas == 192.168.56.31 || $uas == 192.168.56.32 ]]
number_pattern='^[+(0-9][-.()0-9]{0,39}$'
[[ $number =~ $number_pattern ]]
scenarios=$(cd -- "$(dirname -- "$0")" && pwd)
mkdir -- "${1:?use a new evidence directory}"
cd -- "$1"
capture= callee=
cleanup() {
    for pid in "$callee" "$capture"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
sed "s/7000/$number/g" "${5:-$scenarios/p0-uac.xml}" > uac.xml
sdes=${LUMINOR_LAB_SDES_CALLEE:-0}
sdes_caller=${LUMINOR_LAB_SDES_CALLER:-0}
reject_sdes=${LUMINOR_LAB_REJECT_SDES_ANSWER:-0}
reinvite=${LUMINOR_LAB_SDES_REINVITE:-0}
dtmf_info_leg=${LUMINOR_LAB_SDES_DTMF_INFO_LEG:-}
dtmf_options=()
if [[ $dtmf_info_leg ]]; then
    [[ ( $dtmf_info_leg == caller || $dtmf_info_leg == callee ) &&
        $transport == tls && ( $sdes == 1 || $sdes_caller == 1 ) && $reject_sdes == 0 &&
        ( $reinvite == 0 || $reinvite == compatible-change || $reinvite == reverse-change ) ]]
    dtmf_options=(--dtmf-info-leg "$dtmf_info_leg")
    capture_filter+=' or tcp port 5071'
    if [[ $reinvite == compatible-change ]]; then capture_filter+=' or tcp port 5070'; fi
fi
if [[ $reinvite == relay-timeout || $reinvite == answer-* || $reinvite == reverse-answer-* || $reinvite == peer-reject* || $reinvite == reverse-withdraw ]]; then
    [[ $transport == tls && $sdes == 1 && $sdes_caller == 1 && $reject_sdes == 0 ]]
elif [[ $reinvite == compatible || $reinvite == compatible-change || $reinvite == reverse || $reinvite == reverse-change ]]; then
    [[ $transport == tls && ( $sdes == 1 || $sdes_caller == 1 ) && $reject_sdes == 0 ]]
elif [[ $reinvite == reject-offer || $reinvite == reject-codec ]]; then
    [[ $transport == tls && $sdes_caller == 1 && $reject_sdes == 0 ]]
fi
python_caller=$sdes_caller
if [[ $reinvite == compatible* || $reinvite == reverse* || $dtmf_info_leg ]]; then python_caller=1; fi
sdes_options=()
if [[ $reject_sdes != 0 ]]; then
    [[ $transport == tls && $sdes == 1 ]]
    case $reject_sdes in
        1) sdes_options=(--answer-mode plain) ;;
        no-key|bad-key) sdes_options=(--answer-mode "$reject_sdes") ;;
        mixed)
            [[ $sdes_caller == 0 ]]
            sdes_options=(--answer-mode mixed)
            sed -i -e 's/\r$//' -e '/^a=sendrecv$/a m=video 21002 RTP/AVP 31\na=rtpmap:31 H261/90000' uac.xml
            ;;
        *) exit 2 ;;
    esac
    if [[ $sdes_caller == 0 ]]; then
        sed -i '/<recv response="200" rrs=/,$d' uac.xml
        cat >> uac.xml <<'XML'
  <recv response="488" timeout="10000"/>
  <send><![CDATA[
ACK sips:7000@192.168.56.20:5061 SIP/2.0
[last_Via:]
[last_From:]
[last_To:]
Call-ID: [call_id]
CSeq: 1 ACK
Max-Forwards: 70
Content-Length: 0

  ]]></send>
</scenario>
XML
    fi
fi
cp "${6:-$scenarios/p0-uas.xml}" uas.xml
if [[ ${LUMINOR_LAB_SDES_DISABLED_VIDEO:-0} == 1 ]]; then
    [[ $transport == tls && $sdes == 1 && $sdes_caller == 0 && $reject_sdes == 0 ]]
    sdes_options=(--answer-mode disabled-video)
    sed -i -e 's/\r$//' -e '/^a=sendrecv$/a m=video 21002 RTP/AVP 31\na=rtpmap:31 H261/90000' uac.xml
fi
if [[ $transport == tls ]]; then
    sed -i 's/\[transport\]/TLS/g; s/\[remote_ip\]:\[remote_port\]/192.168.56.20:5061/g; s/INVITE sip:/INVITE sips:/' uac.xml
    sed -i 's/\[transport\]/TLS/g; s/\[local_port\]/5061/g' uas.xml
fi
if [[ $reinvite == 1 ]]; then
    [[ $transport == tls && $sdes == 1 && $sdes_caller == 0 && $reject_sdes == 0 ]]
    python3 - <<'PY'
from pathlib import Path

file = Path("uac.xml")
scenario = file.read_text()
start = scenario.index("  <send")
end = scenario.index("</send>", start) + len("</send>")
invite = scenario[start:end]
invite = invite.replace(invite.splitlines()[1], "INVITE [next_url] SIP/2.0", 1)
to = next(line for line in invite.splitlines() if line.startswith("To:"))
invite = invite.replace(to, "[last_To:]", 1).replace("CSeq: 1 INVITE", "CSeq: 2 INVITE")
invite = invite.replace("RTP/AVP", "RTP/SAVP")
ack_start = scenario.index("  <send", end)
ack_end = scenario.index("</send>", ack_start) + len("</send>")
ack = scenario[ack_start:ack_end].replace("CSeq: 1 ACK", "CSeq: 2 ACK")
via = next(line for line in ack.splitlines() if line.startswith("Via:"))
ack = ack.replace(via, "[last_Via:]", 1)
scenario = scenario.replace("CSeq: 2 BYE", "CSeq: 3 BYE")
media_end = scenario.index("</nop>", ack_end) + len("</nop>")
file.write_text(scenario[:media_end] + '\n  <pause milliseconds="300"/>\n' + invite
                + '\n  <recv response="100" optional="true"/>\n  <recv response="488" timeout="5000"/>\n'
                + ack + scenario[media_end:])
PY
fi
ffmpeg -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
tcpdump --immediate-mode -B 4096 -ni lo -U -s0 -w call.pcap "$capture_filter" > tcpdump.log 2>&1 &
capture=$!
if [[ $sdes == 1 || $sdes_caller == 1 ]]; then
    [[ $transport == tls ]]
    if [[ $sdes == 0 ]]; then sdes_options=(--answer-mode rtp); fi
    if [[ $reinvite != 0 && $reinvite != 1 ]]; then sdes_options+=(--reinvite "$reinvite"); fi
    python3 "$scenarios/sdes-uas.py" "$uas" "$callee_port" "$sbc" "${sdes_options[@]}" "${dtmf_options[@]}" > uas.log 2>&1 &
else
    sipp -sf uas.xml -i "$uas" -p "$callee_port" -mi "$uas" "${sipp_transport[@]}" \
        -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -timeout "${call_timeout}s" -timeout_error > uas.log 2>&1 &
fi
callee=$!
sleep .5
kill -0 "$capture" "$callee"
if [[ $python_caller == 1 ]]; then
    caller_options=(--caller)
    if [[ $sdes_caller == 0 ]]; then caller_options+=(--rtp-caller); fi
    if [[ $reject_sdes != 0 ]]; then caller_options+=(--expect-rejection); fi
    if [[ $reinvite != 0 && $reinvite != 1 ]]; then caller_options+=(--reinvite "$reinvite"); fi
    python3 "$scenarios/sdes-uas.py" 192.168.56.10 "$sip_port" "$sbc" "${caller_options[@]}" "${dtmf_options[@]}" > uac.log 2>&1
else
    sipp "$sbc:$sip_port" -sf uac.xml -i "$uac" -p 5060 -mi "$uac" "${sipp_transport[@]}" \
        -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -timeout "${call_timeout}s" -timeout_error > uac.log 2>&1
fi
wait "$callee"
callee=
kill -TERM "$capture"
wait "$capture"
capture=
if [[ $reinvite == reverse-withdraw ]]; then
    tshark -n -r call.pcap -d udp.port==21000,rtp -d udp.port==22000,rtp -Y 'rtp.p_type == 101' \
        -T fields -e ip.src -e ip.dst -e rtp.seq -e udp.length > dtmf-withdraw-sdes.tsv
    awk -v caller="$uac" -v callee="$uas" -v relay="$sbc" '
        $4 != 34 { exit 1 }
        ($1 == caller || $1 == callee) && $2 == relay {
            if ($3 >= 275 && $3 <= 281) sent_before[$1, $3]++
            else if ($3 >= 675 && $3 <= 681) sent_after[$1, $3]++
            else exit 1
            next
        }
        $1 == relay && ($2 == caller || $2 == callee) { forwarded[$2]++; next }
        { exit 1 }
        END {
            for (i = 275; i <= 281; i++) {
                if (sent_before[caller, i] != 1 || sent_before[callee, i] != 1 ||
                    sent_after[caller, i + 400] != 1 || sent_after[callee, i + 400] != 1) exit 1
            }
            if (forwarded[caller] != 7 || forwarded[callee] != 7) exit 1
        }' dtmf-withdraw-sdes.tsv
    tshark -n -r call.pcap -Y 'udp.port == 2223' -T fields -e udp.dstport -e udp.payload |
        python3 -c 'import re
import sys

requests, confirmed = {}, set()
for line in sys.stdin:
    port, packet = line.split()
    cookie, _, body = bytes.fromhex(packet).partition(b" ")
    if port == "2223":
        command = re.search(rb"7:command(?:5:(offer)|6:(answer))", body)
        session = re.search(rb"7:call-id([0-9]+):", body)
        if command and session:
            call_id = body[session.end():session.end() + int(session[1])]
            requests[cookie] = (call_id, command[1] or command[2])
    elif b"15:strict-payloadsi1e" in body and b"6:result2:ok" in body:
        confirmed.add(cookie)
sessions = {call_id for call_id, _ in requests.values()}
commands = [command for _, command in requests.values()]
if len(sessions) != 1 or commands != [b"offer", b"answer"] * 2 or requests.keys() != confirmed:
    raise SystemExit("expected strict replies to both offer/answer pairs for the same NG session")'
    echo 'PASS: SRTP PT101 withdrawn on both legs, with four strict NG confirmations'
fi
if [[ $dtmf_info_leg ]]; then
    rfc_peer=$uac sent=8 received=14 rfc_port=21000 rfc_secure=$sdes_caller
    if [[ $dtmf_info_leg == caller ]]; then rfc_peer=$uas sent=14 received=8 rfc_port=22000 rfc_secure=$sdes; fi
    if [[ $reinvite == *-change ]]; then rfc_port=$((rfc_port + 10)); fi
    tshark -n -r call.pcap -d udp.port==21000,rtp -d udp.port==22000,rtp \
        -d udp.port==21010,rtp -d udp.port==22010,rtp -Y 'rtp.p_type >= 96' \
        -T fields -e frame.number -e ip.src -e ip.dst -e rtp.p_type -e udp.length -e udp.srcport -e udp.dstport \
        > dtmf-event-frames.tsv
    awk -v peer="$rfc_peer" -v relay="$sbc" -v sent="$sent" -v received="$received" -v port="$rfc_port" \
        -v length_on_wire="$((24 + 10 * rfc_secure))" '
        $5 != length_on_wire { exit 1 }
        payload && payload != $4 { exit 1 }
        { payload = $4 }
        $2 == peer && $3 == relay && $6 == port { tx++; next }
        $2 == relay && $3 == peer && $7 == port { rx++; next }
        { exit 1 }
        END { if (tx != sent || rx != received) exit 1 }
    ' dtmf-event-frames.tsv
    echo "PASS: capture has RFC 4733 only on $rfc_peer:$rfc_port ($sent sent, $received received)"
    if [[ $reinvite == *-change ]]; then
        requester=$uac old_port=21000 trace_port=5070 offer_seq=2 reverse=0 secure=$sdes_caller sip_ip=$sbc
        if [[ $reinvite == reverse-change ]]; then
            requester=$uas old_port=22000 trace_port=5071 offer_seq=20 reverse=1 secure=$sdes sip_ip=$uas
        fi
        tshark -n -r call.pcap -d "tcp.port==$trace_port,sip" -d "udp.port==$old_port,rtp" \
            -Y "(ip.addr == $sip_ip && tcp.port == $trace_port && sip.CSeq.seq == $offer_seq && (sip.CSeq.method == \"INVITE\" || sip.Method == \"ACK\")) || (ip.src == $requester && ip.dst == $sbc && udp.srcport == $old_port && udp.length == $((180 + 10 * secure)) && rtp.p_type == 8)" \
            -T fields -e frame.number -e frame.time_relative -e sip.Method -e sip.Status-Code -e udp.srcport \
            -e sip.Call-ID -e tcp.stream -e tcp.srcport \
            > rekey-in-flight.tsv
        awk -F '\t' -v media="$old_port" -v sip="$trace_port" -v reverse="$reverse" '
            $5 == media { audio = $2; if (offer && !answer) count++ }
            $3 == "INVITE" && (($8 == sip) == reverse) && !offer {
                offer = $1; call = $6; stream = $7
                if (!audio || $2 - audio > 0.06) exit 1
            }
            $4 == 200 && (($8 == sip) != reverse) && offer && $6 == call && $7 == stream { answer = $1 }
            $3 == "ACK" && (($8 == sip) == reverse) && answer && $6 == call && $7 == stream { ack = $1 }
            END { if (!call || !offer || !answer || !ack || count < 3) exit 1 }
        ' rekey-in-flight.tsv
        echo 'PASS: original media spans re-INVITE transmission and continues before the answer'
    fi
fi
if [[ $reject_sdes != 0 ]]; then
    grep -F 'Incompatible dialog received ACK and BYE' uas.log
    if [[ $sdes_caller == 1 ]]; then
        grep -Fx 'PASS: caller received and acknowledged final 488' uac.log > rejected-answer.txt
    else
        grep -Eh '^SIP/2.0 488 ' uac_*_messages.log > rejected-answer.txt
        if grep -Eh '^SIP/2.0 2[0-9][0-9] ' uac_*_messages.log; then exit 1; fi
    fi
    sha256sum call.pcap > SHA256SUMS
    exit 0
fi
if [[ $transport == tls ]]; then
    if [[ $reinvite == 1 ]]; then
        grep -Eh '^SIP/2.0 488 ' uac_*_messages.log > rejected-reinvite.txt
    fi
    if [[ ${LUMINOR_LAB_SDES_DISABLED_VIDEO:-0} == 1 ]]; then
        grep -Eh '^m=video 0 RTP/AVP 31[[:space:]]*$' uac_*_messages.log > disabled-video.txt
    fi
    caller_logs=(uac_*_messages.log)
    if [[ $python_caller == 1 ]]; then caller_logs=(uac.log); fi
    incoming=$(awk '/^Call-ID:/ {print $2; exit}' "${caller_logs[@]}" | tr -d '\r')
    logs=(uas_*_messages.log)
    if [[ $sdes == 1 || $sdes_caller == 1 ]]; then logs=(uas.log); fi
    outgoing=$(awk '/^Call-ID:/ {print $2; exit}' "${logs[@]}" | tr -d '\r')
    [[ -n $incoming && $outgoing == B2B.* && $incoming != "$outgoing" ]]
    printf 'PASS: distinct TLS dialogs %s and %s\n' "$incoming" "$outgoing" | tee dialogs.txt
else
    python3 "$scenarios/check-sip-dialogs.py" call.pcap --uac "$uac" --sbc "$sbc" --uas "$uas" | tee dialogs.txt
fi
if [[ $python_caller == 1 ]]; then
    if [[ $sdes_caller == 1 ]]; then grep -F 'PASS: authenticated and decrypted 200 PCMA packets over SRTP' uac.log; fi
    ffmpeg -v error -f alaw -ar 8000 -ac 1 -i received-uac.alaw received-uac.wav
else
    python3 "$scenarios/extract-pcma.py" call.pcap received-uac.wav --sbc "$sbc" --endpoint "$uac" --port 21000
fi
if [[ $sdes == 1 || $sdes_caller == 1 ]]; then
    if [[ $sdes == 1 ]]; then
        grep -Fx 'PASS: authenticated and decrypted 200 PCMA packets over SRTP' uas.log
    fi
    ffmpeg -v error -f alaw -ar 8000 -ac 1 -i received-uas.alaw received-uas.wav
else
    python3 "$scenarios/extract-pcma.py" call.pcap received-uas.wav --sbc "$sbc" --endpoint "$uas" --port 22000
fi
python3 "$scenarios/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
if [[ $reinvite == compatible || $reinvite == compatible-change ]]; then
    grep -F 'PASS: caller acknowledged re-INVITE and received 200 more PCMA packets' uac.log
    grep -F 'PASS: destination received and acknowledged re-INVITE and received 200 more PCMA packets' uas.log
elif [[ $reinvite == reverse || $reinvite == reverse-change || $reinvite == reverse-withdraw ]]; then
    grep -F 'PASS: caller answered destination re-INVITE and received 200 more PCMA packets' uac.log
    grep -F 'PASS: destination initiated re-INVITE and received 200 more PCMA packets' uas.log
elif [[ $reinvite == reverse-answer-* ]]; then
    grep -Fx 'PASS: destination acknowledged re-INVITE 488 without SDP and received BYE' uas.log
    grep -Fx 'PASS: caller received ACK and BYE after the answer was rejected' uac.log
elif [[ $reinvite == reject-offer || $reinvite == reject-codec ]]; then
    grep -Fx 'PASS: caller acknowledged rejected re-INVITE and decrypted 200 more PCMA packets' uac.log
elif [[ $reinvite == relay-timeout ]]; then
    grep -Fx 'PASS: caller acknowledged re-INVITE 503 and decrypted 200 more PCMA packets' uac.log
elif [[ $reinvite == answer-* ]]; then
    expected=488
    if [[ $reinvite == answer-timeout ]]; then expected=503; fi
    if [[ $reinvite == answer-silent ]]; then expected=408; fi
    if [[ $reinvite == answer-481 ]]; then expected=481; fi
    grep -Fx "PASS: caller acknowledged re-INVITE $expected without SDP and received BYE" uac.log
    if [[ $reinvite == answer-silent ]]; then
        grep -Fx 'PASS: silent destination received BYE after re-INVITE timed out' uas.log
    else
        grep -Fx 'PASS: destination received ACK and BYE after the answer was rejected' uas.log
    fi
elif [[ $reinvite == peer-reject* ]]; then
    grep -Fx 'PASS: caller acknowledged rejected re-INVITE and decrypted 200 more PCMA packets' uac.log
    grep -Fx 'PASS: destination rejected re-INVITE, received ACK and decrypted 200 more PCMA packets' uas.log
fi
if [[ $reinvite != 0 && $reinvite != 1 && $reinvite != answer-* && $reinvite != reverse-answer-* ]]; then
    for peer in uac uas; do
        ffmpeg -v error -f alaw -ar 8000 -ac 1 -i "received-$peer-reinvite.alaw" "received-$peer-reinvite.wav"
    done
    python3 "$scenarios/check-pcma-tones.py" received-uac-reinvite.wav received-uas-reinvite.wav | tee tones-reinvite.txt
fi
if [[ $reinvite == compatible-change || $reinvite == reverse-change ]]; then
    for endpoint in 192.168.56.10:21010 "$uas":22010; do
        address=${endpoint%:*} port=${endpoint##*:}
        tshark -r call.pcap -Y "ip.src == $sbc && ip.dst == $address && udp.dstport == $port" \
            -T fields -e frame.number > "media-$port.txt"
        [[ $(wc -l < "media-$port.txt") -ge 200 ]]
    done
    echo 'PASS: RTPengine sent at least 200 packets to each newly negotiated port'
fi
if [[ $reinvite == peer-reject-change ]]; then
    tshark -r call.pcap -Y 'udp.dstport == 2223 && udp contains "m=audio 21010 RTP/SAVP"' \
        -T fields -e frame.number > tentative-sdp.txt
    tshark -r call.pcap -Y 'udp.dstport == 2223 && udp contains "m=audio 21000 RTP/SAVP"' \
        -T fields -e frame.number > confirmed-sdp.txt
    [[ -s tentative-sdp.txt && $(tail -1 confirmed-sdp.txt) -gt $(tail -1 tentative-sdp.txt) ]]
    echo 'PASS: RTPengine received the tentative port and then the confirmed port again'
fi
if [[ ( $reinvite == answer-* && $reinvite != answer-timeout ) || $reinvite == reverse-answer-* ]]; then
    tshark -r call.pcap -Y 'udp.dstport == 2223 && udp contains "7:command6:answer"' \
        -T fields -e frame.number > ng-answers.txt
    [[ $(wc -l < ng-answers.txt) == 1 ]]
    echo 'PASS: no renegotiation answer was applied to RTPengine'
fi
sha256sum call.pcap > SHA256SUMS
