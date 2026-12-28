#!/usr/bin/env bash
# Run in a disposable Debian container with --network none and a private tmpfs
# mounted at /var/lib/luminor-packet-capture (uid/gid 29874, mode 0700).
set -euo pipefail
umask 077
export LC_ALL=C
binary=${1:?Linux executor binary}
[[ $EUID == 0 && -f /.dockerenv && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
state=/var/lib/luminor-packet-capture
mountpoint -q "$state"
[[ -z $(find "$state" -mindepth 1 -print -quit) ]]
if [[ -e /etc/luminor/sbc || -e /run/luminor-packet-capture ]]; then exit 1; fi
work=$(mktemp -d)
daemon=''
api_pid=''
cleanup() {
    if [[ $api_pid ]]; then kill -TERM "$api_pid" 2>/dev/null || true; wait "$api_pid" || true; fi
    if [[ $daemon ]]; then kill -TERM "$daemon" 2>/dev/null || true; wait "$daemon" || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
ip -o link show dev lo | grep -Eq '<[^>]*\bUP\b'
install -d -m 0755 /etc/luminor/sbc
install -d -m 0750 -o 29874 -g 29874 /run/luminor-packet-capture
printf 'socket=udp:127.0.0.1:5072\n' >/etc/luminor/sbc/opensips.cfg
printf '[rtpengine]\ninterface=127.0.0.1\nport-min=43000\nport-max=43003\n' >/etc/luminor/sbc/rtpengine.conf
chmod 0644 /etc/luminor/sbc/*.cfg /etc/luminor/sbc/*.conf
sip_sha=$(sha256sum </etc/luminor/sbc/opensips.cfg)
media_sha=$(sha256sum </etc/luminor/sbc/rtpengine.conf)
cat >/etc/luminor/sbc/packet-capture.json <<EOF
{"node":"validator","allow_any":true,"allow_general":true,"default_seconds":2,"max_seconds":15,
 "config_sha256":{"opensips.cfg":"${sip_sha%% *}","rtpengine.conf":"${media_sha%% *}"},
 "bindings":[{"interface":"lo","address":"127.0.0.1","sip_udp":[5072],
 "rtp":[{"from":43000,"to":43000}],"rtcp":[{"from":43001,"to":43001}]}]}
EOF
chmod 0644 /etc/luminor/sbc/packet-capture.json
printf '%s\n' 'LUMINOR_OBSERVABILITY_CDR_JOURNAL=/var/lib/luminor-packet-capture/events.log' \
    'LUMINOR_OBSERVABILITY_ROUTING_JOURNAL=/var/lib/luminor-packet-capture/routing.log' >/etc/luminor/sbc/observability-compiler.env
if "$binary" --check-storage 2>/dev/null; then exit 1; fi
rm /etc/luminor/sbc/observability-compiler.env
start_daemon() {
    "$binary" --check-storage
    setpriv --reuid=29874 --regid=29874 --clear-groups --inh-caps=+net_raw --ambient-caps=+net_raw \
        --bounding-set=-all,+net_raw --no-new-privs "$binary" >>"$work/service.log" 2>&1 &
    daemon=$!
    for _ in {1..50}; do
        if [[ $(status 1 0 GET /options 2>/dev/null) == 200 ]]; then return; fi
        sleep .1
    done
    cat "$work/service.log" >&2
    return 1
}
api() {
    local owner=$1 full=$2 method=$3 path=$4
    shift 4
    curl --silent --show-error --unix-socket /run/luminor-packet-capture/control.sock \
        -H "X-Luminor-Capture-Owner: $owner" -H "X-Luminor-Capture-Full: $full" \
        -X "$method" "http://localhost/v1/packet-captures$path" "$@"
}
status() {
    api "$@" -o /dev/null -w '%{http_code}'
}
field() {
    python3 -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}
start_capture() {
    api 1 "$1" POST '' --json "{\"node\":\"validator\",\"interface\":\"lo\",\"profile\":\"$2\",\"duration_seconds\":$3,\"max_bytes\":$4,\"filters\":{\"host_ip\":\"127.0.0.1\"}}" | field id
}
finished() {
    local id=$1 response
    for _ in {1..100}; do
        response=$(api 1 1 GET "/$id")
        if [[ $(field status <<<"$response") == completed ]]; then printf '%s\n' "$response"; return; fi
        if [[ $(field status <<<"$response") == failed ]]; then cat "$work/service.log" >&2; return 1; fi
        sleep .10
    done
    cat "$work/service.log" >&2
    return 1
}
send_udp() {
    python3 - "$1" <<'PY'
import socket, struct, sys, time
mode = sys.argv[1]
request = (b"OPTIONS sip:fixture@127.0.0.1 SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:5091;branch=z9hG4bK-sbc\r\n"
           b"From: <sip:source@127.0.0.1>;tag=sbc\r\nTo: <sip:fixture@127.0.0.1>\r\nCall-ID: capture-fixture\r\n"
           b"CSeq: 1 OPTIONS\r\nMax-Forwards: 70\r\nContent-Length: 0\r\n\r\n")
rtp = struct.pack("!BBHII", 0x80, 8, 1, 160, 1234) + bytes([0xd5]) * 160
rtcp = struct.pack("!BBHIIIIII", 0x80, 200, 6, 1234, 0, 0, 160, 1, 160)
payloads = [(5072, request), (5092, request)] if mode == "sip" else [(43000, rtp), (43001, rtcp)]
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
    for _ in range(5):
        for port, payload in payloads:
            sender.sendto(payload, ("127.0.0.1", port))
        time.sleep(.04)
PY
}

start_daemon
[[ $(status 0 0 GET '') == 403 ]]
[[ $(status 1 0 POST '' --json '{"node":"validator","interface":"lo","profile":"rtp"}') == 403 ]]
[[ $(status 1 0 POST '' --json '{"node":"validator","interface":"lo","profile":"udp"}') == 403 ]]
[[ $(status 1 1 POST '' --json '{"node":"validator","interface":"lo","profile":"sip","filters":{"host_ip":"127.0.0.1 or ip"}}') == 422 ]]
[[ $(status 1 1 POST '' --json '{"node":"validator","interface":"lo","profile":"sip","duration_seconds":999}') == 422 ]]
id=$(start_capture 0 sip 12 100000)
[[ $(status 2 1 GET "/$id") == 404 ]]
[[ $(status 1 0 POST '' --json '{"node":"validator","interface":"lo","profile":"sip"}') == 409 ]]
sleep .4
send_udp sip
[[ $(status 1 0 POST "/$id/stop") == 200 ]]
[[ $(finished "$id" | field reason) == user_stop ]]
api 1 0 GET "/$id/download" >"$work/sip.pcap"
tcpdump -n -r "$work/sip.pcap" -A >"$work/sip.txt" 2>/dev/null
grep -Fq 'OPTIONS sip:fixture' "$work/sip.txt"
if grep -Fq '.5092:' "$work/sip.txt"; then exit 1; fi
[[ $(status 2 1 GET "/$id/download") == 404 ]]
[[ $(status 1 1 DELETE "/$id") == 204 ]]
[[ $(status 1 1 GET "/$id") == 404 ]]

media=$(start_capture 1 sip_rtp_rtcp 2 100000)
sleep .4
send_udp media
[[ $(finished "$media" | field reason) == time_limit ]]
[[ $(status 1 0 GET "/$media/download") == 403 ]]
api 1 1 GET "/$media/download" >"$work/media.pcap"
tshark -r "$work/media.pcap" -d udp.port==43000,rtp -d udp.port==43001,rtcp -T fields -e rtp.version -e rtcp.pt 2>/dev/null >"$work/media.txt"
grep -Eq '^2[[:space:]]' "$work/media.txt"
grep -Eq '^[[:space:]]+200$' "$work/media.txt"

small=$(start_capture 0 sip 12 100)
sleep .4
send_udp sip
[[ $(finished "$small" | field reason) == size_limit ]]
api 1 0 GET "/$small/download" >"$work/limit.pcap"
[[ $(stat -c %s "$work/limit.pcap") == 24 ]]
tcpdump -r "$work/limit.pcap" >/dev/null 2>&1

drift=$(start_capture 0 sip 10 100000)
sleep .4
send_udp sip
printf '# fixture configuration changed\n' >>/etc/luminor/sbc/opensips.cfg
for _ in {1..70}; do
    result=$(api 1 0 GET "/$drift")
    if [[ $(field status <<<"$result") == failed ]]; then break; fi
    sleep .1
done
[[ $(field reason <<<"$result") == configuration_changed ]]
printf 'socket=udp:127.0.0.1:5072\n' >/etc/luminor/sbc/opensips.cfg
[[ $(status 1 0 GET "/$drift/download") == 409 ]]

abandoned=$(start_capture 0 sip 15 100000)
sleep .3
kill -KILL "$daemon"
wait "$daemon" 2>/dev/null || true
daemon=''
start_daemon
[[ $(api 1 0 GET "/$abandoned" | field reason) == executor_restarted ]]
[[ $(status 1 1 GET "/$abandoned/download") == 409 ]]
api 1 1 GET /metrics | grep -q '^luminor_packet_capture_active 0$'
printf 'PASS captura SIP filtrada, RTP/RTCP, parada, tempo, tamanho, PCAP, RBAC local e recuperação\n'

if [[ ${LUMINOR_CAPTURE_API_PROOF:-0} == 1 ]]; then
    # PostgreSQL is prepared in a disposable companion via a private shared socket.
    : "${LUMINOR_CAPTURE_API_BINARY:?Management API binary}"
    install -d -m 0700 -o 29875 -g 29874 /run/luminor-packet-capture-api-proof
    credentials=/run/luminor-packet-capture-api-proof
    printf 'host=/var/run/postgresql dbname=pcap_proof user=capture_api sslmode=disable\n' >"$credentials/db"
    openssl rand -hex 32 >"$credentials/totp"
    chown 29875:29874 "$credentials/db" "$credentials/totp"
    api_args=(-db-url-file "$credentials/db" -totp-key-file "$credentials/totp")
    if [[ ${LUMINOR_CAPTURE_WEB_ROOT:-} ]]; then api_args+=(-web-root "$LUMINOR_CAPTURE_WEB_ROOT"); fi
    setpriv --reuid=29875 --regid=29874 --clear-groups --inh-caps=-all --ambient-caps=-all \
        --bounding-set=-all --no-new-privs "$LUMINOR_CAPTURE_API_BINARY" "${api_args[@]}" >"$work/api.log" 2>&1 &
    api_pid=$!
    for _ in {1..40}; do
        if [[ $(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/api/v1/packet-captures) == 401 ]]; then break; fi
        sleep .15
    done
    python3 - "${LUMINOR_CAPTURE_PROOF_PASSWORD_FILE:?credential produced by fixture}" "$work/api.pcap" <<'PY'
import json, pathlib, secrets, socket, sys, time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

def call(method, path, expected, token=None, payload=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request("http://127.0.0.1:8080/api/v1/" + path,
                      None if payload is None else json.dumps(payload).encode(), headers, method=method)
    try:
        with urlopen(request, timeout=8) as response:
            status, data = response.status, response.read()
    except HTTPError as error:
        status, data = error.code, error.read()
    assert status == expected, (method, path, status, expected)
    return data

def login(username, password):
    return json.loads(call("POST", "auth/login", 200, payload={"username": username, "password": password}))["access_token"]

admin = login("captureadmin", pathlib.Path(sys.argv[1]).read_text().strip())
other_pass = secrets.token_hex(20)
other_name = "captureother-" + secrets.token_hex(5)
call("POST", "users", 201, admin, {"username":other_name,"role":"admin","password":other_pass})
other = login(other_name, other_pass)
operator_pass = secrets.token_hex(20)
operator_name = "captureoperator-" + secrets.token_hex(5)
call("POST", "users", 201, admin, {"username":operator_name,"role":"operator","password":operator_pass})
operator = login(operator_name, operator_pass)
base = "packet-captures"
call("GET", base + "/options", 401)
call("GET", base + "/options", 403, operator)
call("GET", base + "/options", 200, admin)
request = {"node":"validator", "interface":"lo", "profile":"sip", "duration_seconds":9, "max_bytes":100000}
description = json.loads(call("POST", base, 202, admin, request))
item = base + "/" + description["id"]
call("GET", item, 404, other)
time.sleep(.5)
payload = (b"OPTIONS sip:api-fixture@127.0.0.1 SIP/2.0\r\nVia: SIP/2.0/UDP 127.0.0.1:5091;branch=z9hG4bK-proof\r\n"
           b"From: <sip:source@127.0.0.1>;tag=proof\r\nTo: <sip:api-fixture@127.0.0.1>\r\nCall-ID: proof\r\n"
           b"CSeq: 1 OPTIONS\r\nMax-Forwards: 70\r\nContent-Length: 0\r\n\r\n")
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
    sender.sendto(payload, ("127.0.0.1", 5072))
time.sleep(.3)
call("POST", item + "/stop", 200, admin)
for _ in range(40):
    status = json.loads(call("GET", item, 200, admin))
    if status.get("downloadable"):
        break
    time.sleep(.1)
assert status["status"] == "completed" and status["packets"] >= 1, status.get("status")
call("GET", item + "/download", 404, other)
pathlib.Path(sys.argv[2]).write_bytes(call("GET", item + "/download", 200, admin))
call("DELETE", item, 204, admin)
call("GET", item, 404, admin)
print("PASS Management API autenticada → executor real → download PCAP, incluindo RBAC e segregação por proprietário")
PY
    tcpdump -r "$work/api.pcap" -A >"$work/api-pcap.txt" 2>/dev/null
    grep -Fq 'OPTIONS sip:api-fixture' "$work/api-pcap.txt"
    if [[ ${LUMINOR_CAPTURE_WEB_ROOT:-} ]]; then
        printf 'WEB_PROOF_READY\n'
        for _ in {1..60}; do
            if [[ -f /browser-result/PASS ]]; then break; fi
            send_udp sip
            sleep .75
        done
        [[ -f /browser-result/PASS ]]
    fi
    kill -TERM "$api_pid"
    wait "$api_pid"
    api_pid=''
fi
