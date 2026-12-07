#!/usr/bin/env bash
# Exercise mutually authenticated TLS and the SDES media profiles in Debian.
set -euo pipefail
umask 077
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
out=$(realpath -m -- "${1:?use a new evidence directory}")
mode=${2:-valid}
offer=${LUMINOR_LAB_SDES_OFFER:-secure}
reinvite=${LUMINOR_LAB_SDES_REINVITE:-0}
caller_id=${LUMINOR_LAB_VERIFY_CALLER_ID:-0}
dtmf_info_leg=${LUMINOR_LAB_SDES_DTMF_INFO_LEG:-}
case $mode in
    valid|invalid-egress|sdes-ingress|sdes-egress|sdes-both) ;;
    *) exit 2 ;;
esac
[[ $offer == secure || $mode == sdes-ingress || $mode == sdes-both ]] || exit 2
[[ -z $dtmf_info_leg || ( ( $dtmf_info_leg == caller || $dtmf_info_leg == callee ) &&
    $mode == sdes-both && $reinvite == 0 && $caller_id == 0 && $offer == secure ) ]] || exit 2
if [[ $caller_id != 0 ]]; then
    [[ ( $caller_id == 1 || $caller_id == denials ) && $mode == sdes-both && $offer == secure && $reinvite == 0 ]] || exit 2
    export LUMINOR_LAB_SIP_FROM_USER=551132451234
    export LUMINOR_LAB_EXPECTED_FROM_URI=sip:+551132451235@192.168.56.20
fi
if [[ $reinvite == relay-timeout || $reinvite == answer-* || $reinvite == reverse-answer-* || $reinvite == peer-reject* ]]; then
    [[ $mode == sdes-both && $offer == secure ]] || exit 2
fi
if [[ ${3:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" "$mode" --inside
fi
if [[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]] ||
   [[ $(ip -o link show | wc -l) != 1 || -n $(ip route show default) ]]; then
    echo 'Lab requires a new namespace containing only loopback' >&2
    exit 1
fi
cd -- "$repo"
mkdir -- "$out"
d=$out/pki
mkdir -- "$d"
bash lab/generate-tls-lab-pki.sh "$d" P1-Lab-CA sbc uac uas
openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj /CN=untrusted \
    -days 1 -keyout "$d/untrusted-key.pem" -out "$d/untrusted.pem"
render_options=()
if [[ $reinvite == answer-timeout ]]; then render_options=(--rtp-timeout 5 --silent-timeout 5); fi
python3 lab/render-p0.py --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$d/config" "${render_options[@]}"
python3 - "$d" "$mode" "$caller_id" "$dtmf_info_leg" <<'PY'
import json
from pathlib import Path
import sys

directory = Path(sys.argv[1])
profile = json.loads(Path("engines/opensips/templates/p1-trunks.example.json").read_text())
for trunk in profile["trunks"]:
    trunk.update(transport="tls", port=5061)
    if sys.argv[4] == "caller" and trunk["id"] == "pbx":
        trunk["reuse_tls_flow"] = True
    if sys.argv[3] != "0" and trunk["id"] == "pbx":
        trunk["caller_id"] = {
            "allowed": ["551132451234", "+551132451235"],
            "replacement": "+551132451235",
        }
profile["tls"] = {
    "certificate": str(directory / "sbc.pem"),
    "private_key": str(directory / "sbc-key.pem"),
    "ingress_ca": str(directory / "ca.pem"),
    "egress_ca": str(directory / "ca.pem"),
}
if sys.argv[2].startswith("sdes-"):
    caller = "rtp" if sys.argv[2] == "sdes-egress" else "sdes"
    callee = "rtp" if sys.argv[2] == "sdes-ingress" else "sdes"
    profile["media_profiles"] = {"secure": {"caller": caller, "callee": callee, "allowed_codecs": ["PCMA"]}}
    if sys.argv[4]:
        profile["media_profiles"]["secure"]["dtmf_info_leg"] = sys.argv[4]
    profile["routes"][0]["media_profile"] = "secure"
(directory / "profile.json").write_text(json.dumps(profile))
PY
python3 engines/opensips/compile-trunks.py "$d/profile.json" --out "$d/generated.cfg"
if [[ $reinvite == relay-timeout || $reinvite == answer-timeout || $reinvite == answer-silent ]]; then
    python3 lab/configure-sdes-timeout-test.py "$d/generated.cfg" "$reinvite"
fi
mv "$d/generated.cfg" "$d/config/opensips.cfg"
ip link set lo up
for i in 10 20 30; do ip addr add "192.168.56.$i/32" dev lo; done
pids=()
cleanup() { if (("${#pids[@]}")); then kill -TERM "${pids[@]}" 2>/dev/null || true; wait "${pids[@]}" 2>/dev/null || true; fi; }
trap cleanup EXIT
python3 -u lab/run-p0-sbc.py --config-dir "$d/config" --module-dir "${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}" --logs "$out/engines" >"$out/launcher.log" 2>&1 &
engine=$!; pids+=("$engine")
for i in $(seq 1 60); do grep -q 'Listeners available' "$out/launcher.log" && break; kill -0 "$engine"; sleep .25; done
grep 'Listeners available' "$out/launcher.log"
if [[ $reinvite == relay-timeout || $reinvite == answer-timeout ]]; then
    export LUMINOR_LAB_RELAY_PID=$(pgrep -P "$engine" -x rtpengine)
    [[ $LUMINOR_LAB_RELAY_PID =~ ^[0-9]+$ ]]
fi
cd "$out"
python3 - "$d" "$mode" <<'PY' | tee ingress-negative.txt
from pathlib import Path
import socket
import ssl
import sys

directory = Path(sys.argv[1])
for name, alerts in ((None, {"TLSV13_ALERT_CERTIFICATE_REQUIRED"}),
                     ("untrusted", {"TLSV1_ALERT_UNKNOWN_CA", "SSLV3_ALERT_BAD_CERTIFICATE"})):
    context = ssl.create_default_context(cafile=str(directory / "ca.pem"))
    if name:
        context.load_cert_chain(directory / f"{name}.pem", directory / f"{name}-key.pem")
    try:
        with socket.create_connection(("192.168.56.20", 5061), timeout=3,
                                      source_address=("192.168.56.10", 0)) as raw:
            with context.wrap_socket(raw, server_hostname="sbc") as endpoint:
                endpoint.recv(4096)
    except ssl.SSLError as error:
        if error.reason not in alerts:
            raise
        print(f"PASS: ingress {name or 'no certificate'} -> {error.reason}")
    else:
        raise RuntimeError(f"server did not reject {name or 'missing client certificate'}")
PY
tls_options=()
if [[ $mode == invalid-egress ]]; then tls_options=(--untrusted-egress); fi
if [[ $reinvite == answer-* || $reinvite == reverse* ]]; then tls_options=(--listen-caller); fi
python3 -u "$repo/lab/sipp/p1-tls-endpoints.py" "$d" "${tls_options[@]}" > tls-endpoints.log 2>&1 &
proxy=$!; pids+=("$proxy")
for i in $(seq 1 20); do grep -q READY tls-endpoints.log && break; kill -0 "$proxy"; sleep .1; done
grep READY tls-endpoints.log
if [[ $offer != secure || $caller_id == denials ]]; then
    tcpdump --immediate-mode -ni lo -U -s0 -w rejected-offer.pcap 'tcp port 5061 or udp' > tcpdump.log 2>&1 &
    capture=$!; pids+=("$capture")
    for i in $(seq 1 30); do grep -q 'listening on' tcpdump.log && break; kill -0 "$capture"; sleep .1; done
    grep -q 'listening on' tcpdump.log
    if [[ $caller_id == denials ]]; then
        for denial in number privacy require proxy-require; do
            python3 "$repo/lab/sipp/sdes-uas.py" 192.168.56.10 5070 192.168.56.20 --caller --caller-id-rejection "$denial"
        done | tee caller-id-denials.log
    else
        python3 "$repo/lab/sipp/sdes-uas.py" 192.168.56.10 5070 192.168.56.20 --caller --offer-mode "$offer" | tee rejected-offer.log
    fi
    kill -TERM "$capture"; wait "$capture"
    unset 'pids[-1]'
    tshark -r rejected-offer.pcap \
        -Y 'ip.addr == 192.168.56.30 || (udp && ip.addr == 192.168.56.10) || udp.dstport == 2223' \
        -T fields -e frame.number > unexpected-traffic.txt
    test ! -s unexpected-traffic.txt
    python3 "$repo/lab/rtpengine_ng.py" list | tee sessions-after.json
    python3 -c 'import json, sys; result = json.load(sys.stdin); assert result["result"] == "ok" and not result["calls"]' < sessions-after.json
    sha256sum rejected-offer.pcap > SHA256SUMS
    if [[ $caller_id != denials ]]; then exit 0; fi
fi
if [[ $mode == sdes-* ]]; then
    sdes_caller=1 sdes_callee=1
    if [[ $mode == sdes-egress ]]; then sdes_caller=0; fi
    if [[ $mode == sdes-ingress ]]; then sdes_callee=0; fi
    LUMINOR_LAB_SIP_TRANSPORT=tls LUMINOR_LAB_SDES_CALLER=$sdes_caller LUMINOR_LAB_SDES_CALLEE=$sdes_callee \
        bash "$repo/lab/sipp/verify-published-call.sh" "$out/call" 192.168.56.20
    grep -E '^TLS TLSv1\.[23] .* -> 192\.168\.56\.20:5061$' tls-endpoints.log
    grep -E '^TLS TLSv1\.[23] .* -> 192\.168\.56\.30:5071$' tls-endpoints.log
    tshark -r "$out/call/call.pcap" \
        -Y 'udp && ((ip.src == 192.168.56.10 && ip.dst == 192.168.56.30) || (ip.src == 192.168.56.30 && ip.dst == 192.168.56.10))' \
        -T fields -e frame.number > "$out/call/direct-media.txt"
    test ! -s "$out/call/direct-media.txt"
    if [[ $dtmf_info_leg ]]; then
        rfc_peer=192.168.56.10 sent=8 received=14
        if [[ $dtmf_info_leg == caller ]]; then rfc_peer=192.168.56.30 sent=14 received=8; fi
        tshark -n -r "$out/call/call.pcap" -d udp.port==21000,rtp -d udp.port==22000,rtp \
            -Y 'rtp.p_type >= 96' -T fields -e frame.number -e ip.src -e ip.dst -e rtp.p_type -e udp.length \
            > "$out/call/dtmf-event-frames.tsv"
        awk -v peer="$rfc_peer" -v sent="$sent" -v received="$received" '
            $5 != 34 { exit 1 }
            payload && payload != $4 { exit 1 }
            { payload = $4 }
            $2 == peer && $3 == "192.168.56.20" { tx++; next }
            $2 == "192.168.56.20" && $3 == peer { rx++; next }
            { exit 1 }
            END { if (tx != sent || rx != received) exit 1 }
        ' "$out/call/dtmf-event-frames.tsv"
        echo "PASS: capture has RFC 4733 only on $rfc_peer ($sent sent, $received received)"
    fi
    if [[ $reinvite == answer-timeout ]]; then
        for i in $(seq 1 24); do
            python3 "$repo/lab/rtpengine_ng.py" list > sessions-wait.json
            if python3 -c 'import json, sys; sys.exit(bool(json.load(sys.stdin)["calls"]))' < sessions-wait.json; then break; fi
            sleep .5
        done
    fi
    python3 "$repo/lab/rtpengine_ng.py" list | tee sessions-after.json
    python3 -c 'import json, sys; result = json.load(sys.stdin); assert result["result"] == "ok" and not result["calls"]' < sessions-after.json
    if [[ $reinvite == peer-reject* ]]; then
        kill -0 "$engine"
        kill -TERM "$engine"
        wait "$engine"
        pids=("$proxy")
        if grep -Eiq 'segfault|segmentation fault|signal 11' engines/opensips.log; then
            echo 'FAIL: OpenSIPS crashed during the call or shutdown' >&2
            exit 1
        fi
        echo 'PASS: OpenSIPS stopped without a segmentation fault'
    fi
    exit 0
fi
for peer in uac uas; do
 f=440; if [[ $peer == uas ]]; then f=880; fi
 ffmpeg -v error -f lavfi -i "sine=frequency=$f:sample_rate=8000:duration=4" -ac 1 -f alaw "$peer.alaw"
 cp "$repo/lab/sipp/p0-$peer.xml" "$peer.xml"
done
sed -i 's/\[transport\]/TLS/g; s/\[remote_ip\]:\[remote_port\]/192.168.56.20:5061/g; s/INVITE sip:7000/INVITE sips:7000/' uac.xml
sed -i 's/\[transport\]/TLS/g; s/\[local_port\]/5061/g' uas.xml
tcpdump --immediate-mode -ni lo -U -s0 -w call.pcap 'tcp port 5061 or udp or tcp port 5070 or tcp port 5071' > tcpdump.log 2>&1 &
capture=$!; pids+=("$capture")
sipp -sf uas.xml -i 192.168.56.30 -p 5071 -mi 192.168.56.30 -t t1 -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -l 1 -trace_msg -trace_err -timeout 25s -timeout_error > uas.log 2>&1 &
uas=$!; pids+=("$uas")
sleep .5
sipp 192.168.56.20:5070 -sf uac.xml -i 192.168.56.10 -p 5061 -mi 192.168.56.10 -t t1 -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -l 1 -trace_msg -trace_err -timeout 25s -timeout_error > uac.log 2>&1 &
uac=$!; pids+=("$uac")
if [[ $mode == invalid-egress ]]; then
    if wait "$uac"; then echo 'Unexpected completed call' >&2; exit 1; fi
    sleep .25
    kill -TERM "$capture"; wait "$capture"
    grep -Ei 'certificate verify failed|self.signed certificate|unable to get local issuer' engines/opensips.log
    grep -q "TLS TLSv1.3 ('192.168.56.10'" tls-endpoints.log
    if grep -q "TLS TLSv1.3 ('192.168.56.20'" tls-endpoints.log; then exit 1; fi
    test -z "$(tshark -r call.pcap -Y 'tcp.dstport == 5071 && tcp.len > 0' -T fields -e tcp.len)"
    sha256sum call.pcap
    exit 0
fi
wait "$uac" || { tail -35 uac.log; cat tls-endpoints.log; tail -35 engines/opensips.log; exit 1; }
wait "$uas" || { tail -35 uas.log; exit 1; }
sleep .25
kill -TERM "$capture"; wait "$capture"
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uac.wav --endpoint 192.168.56.10 --port 21000
python3 "$repo/lab/sipp/extract-pcma.py" call.pcap received-uas.wav --endpoint 192.168.56.30 --port 22000
python3 "$repo/lab/sipp/check-pcma-tones.py" received-uac.wav received-uas.wav | tee tones.txt
python3 "$repo/lab/rtpengine_ng.py" list | tee sessions-after.json
cat tls-endpoints.log
sha256sum call.pcap
