#!/usr/bin/env bash
# Verify idempotent RTP relay context clearing on a private local SIP route.
set -euo pipefail
umask 077
out=$(realpath -m -- "${1:?use a new evidence directory}")
if [[ ${2:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip link set lo up
modules=$(realpath -e -- "${LUMINOR_LAB_MODULE_DIR:-/usr/lib/x86_64-linux-gnu/opensips/modules}")
[[ $modules =~ ^/[[:alnum:]_./+-]+$ ]]
mkdir -m 0700 -- "$out"
{
    printf 'mpath="%s/"\n' "$modules"
    cat <<'CFG'
stderror_enabled=yes
syslog_enabled=no
socket=udp:127.0.0.1:15060
loadmodule "proto_udp.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
loadmodule "rr.so"
loadmodule "dialog.so"
loadmodule "rtp_relay.so"
route {
    if ($rm != "OPTIONS") { exit; }
    $rtp_relay_ctx(flags) = "codec-mask-PCMA";
    if ($rtp_relay_ctx(flags) != "codec-mask-PCMA") { send_reply(500, "Set failed"); exit; }
    $rtp_relay_ctx(flags) = NULL;
    if ($rtp_relay_ctx(flags) != NULL) { send_reply(500, "Null clear failed"); exit; }
    $rtp_relay_ctx(flags) = NULL;
    if ($rtp_relay_ctx(flags) != NULL) { send_reply(500, "Repeated null clear failed"); exit; }
    $rtp_relay_ctx(flags) = "codec-mask-PCMU";
    if ($rtp_relay_ctx(flags) != "codec-mask-PCMU") { send_reply(500, "Reset failed"); exit; }
    $rtp_relay_ctx(flags) = "";
    if ($rtp_relay_ctx(flags) != NULL) { send_reply(500, "Empty clear failed"); exit; }
    $rtp_relay_ctx(flags) = "";
    if ($rtp_relay_ctx(flags) != NULL) { send_reply(500, "Repeated empty clear failed"); exit; }
    send_reply(200, "OK");
    exit;
}
CFG
} >"$out/opensips.cfg"
opensips -C -f "$out/opensips.cfg" >"$out/config-check.log" 2>&1
opensips -F -f "$out/opensips.cfg" >"$out/opensips.log" 2>&1 &
sip=$!
cleanup() {
    kill -TERM "$sip" 2>/dev/null || true
    wait "$sip" || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for _ in {1..50}; do
    if ss -Hlun 'sport = :15060' | grep -Fq '127.0.0.1:15060'; then break; fi
    kill -0 "$sip"
    sleep .1
done
ss -Hlun 'sport = :15060' | grep -Fq '127.0.0.1:15060'
python3 - <<'PY' | tee "$out/sip-result.txt"
import socket
from uuid import uuid4

key = uuid4().hex
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as endpoint:
    endpoint.bind(("127.0.0.1", 0))
    address, port = endpoint.getsockname()
    endpoint.connect(("127.0.0.1", 15060))
    endpoint.settimeout(2)
    headers = [
        "OPTIONS sip:127.0.0.1:15060 SIP/2.0",
        f"Via: SIP/2.0/UDP {address}:{port};branch=z9hG4bK{key};rport",
        "Max-Forwards: 70",
        f"From: <sip:fixture@127.0.0.1>;tag={key}",
        "To: <sip:127.0.0.1:15060>",
        f"Call-ID: {key}@127.0.0.1",
        "CSeq: 1 OPTIONS",
        "Content-Length: 0",
        "",
        "",
    ]
    endpoint.send("\r\n".join(headers).encode("ascii"))
    response = endpoint.recv(8192)
    assert response.startswith(b"SIP/2.0 200 OK\r\n"), response.splitlines()[0]
print("PASS: non-empty values read back and both clear forms remained empty on repetition")
PY
(cd "$modules" && sha256sum rtp_relay.so) >"$out/modules.sha256"
grep -F 'setting PV failed' "$out/opensips.log" >"$out/rtp-context-clear-errors.log" || [[ $? == 1 ]]
if [[ -s $out/rtp-context-clear-errors.log ]]; then
    cat "$out/rtp-context-clear-errors.log" >&2
    exit 1
fi
