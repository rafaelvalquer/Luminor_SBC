#!/usr/bin/env bash
# Run as root in an offline Debian lab container with /src read-only and /evidence writable.
set -euo pipefail
export LC_ALL=C
if [[ $EUID != 0 || $(ls /sys/class/net) != lo || ! -w /evidence ]]; then
    echo 'Use a disposable root lab container with only loopback and a writable /evidence.' >&2
    exit 2
fi
ip link set lo up
for address in 192.168.56.10 192.168.56.20 192.168.56.21; do
    ip address add "$address/32" dev lo
done
cd /src
mkdir /evidence/configs
module=$(find /usr/lib -type f -name b2b_logic.so -print -quit)
test -n "$module"
opensips -V | head -n 3 > /evidence/version.txt
python3 -B - "${module%/*}" <<'PY'
import json
import runpy
import sys
from pathlib import Path

compile_profile = runpy.run_path("engines/opensips/compile-trunks.py")["compile_profile"]
root = Path("engines/opensips/templates")
base = (root / "p0.cfg").read_text()
profile = json.loads((root / "p1-trunks.example.json").read_text())
for suffix in (20, 21):
    profile["listener"] = f"192.168.56.{suffix}"
    config = compile_profile(profile, base)
    assert f"socket=udp:192.168.56.{suffix}:5060" in config
    Path(f"/evidence/configs/{suffix}.cfg").write_text(f'mpath="{sys.argv[1]}/"\n{config}')
PY

engine=
stop() {
    if [[ $engine ]]; then
        kill -TERM "$engine"
        wait "$engine" || :
        engine=
    fi
}
trap stop EXIT
for step in before:20 switched:21 restored:20; do
    name=${step%:*}
    suffix=${step#*:}
    listener=192.168.56.$suffix
    config=/evidence/configs/$suffix.cfg
    opensips -C -f "$config" >"/evidence/$name.syntax.log" 2>&1
    opensips -F -f "$config" >"/evidence/$name.opensips.log" 2>&1 &
    engine=$!
    for _ in {1..40}; do
        kill -0 "$engine"
        if ss -H -lun '( sport = :5060 )' | grep -Fq "$listener:5060"; then break; fi
        sleep .1
    done
    ss -H -lun '( sport = :5060 or sport = :15060 )' >"/evidence/$name.listeners.txt"
    grep -Fq "$listener:5060" "/evidence/$name.listeners.txt"
    grep -Fq '127.0.0.1:15060' "/evidence/$name.listeners.txt"
    [[ $(grep -Fc ':5060' "/evidence/$name.listeners.txt") == 1 ]]
    python3 -B - "$listener" <<'PY' | tee "/evidence/$name.sip-options.txt"
import socket
import sys
import uuid

host = sys.argv[1]
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
    sock.bind(("192.168.56.10", 0))
    sock.settimeout(2)
    ip, port = sock.getsockname()
    token = uuid.uuid4().hex
    headers = [f"OPTIONS sip:7000@{host} SIP/2.0",
               f"Via: SIP/2.0/UDP {ip}:{port};branch=z9hG4bK{token};rport",
               f"From: <sip:lab@{ip}>;tag={token}", f"To: <sip:7000@{host}>",
               f"Call-ID: {token}@{ip}", "Max-Forwards: 70", "CSeq: 1 OPTIONS", "Content-Length: 0"]
    sock.sendto(("\r\n".join(headers) + "\r\n\r\n").encode(), (host, 5060))
    data, address = sock.recvfrom(8192)
    assert address == (host, 5060) and data.startswith(b"SIP/2.0 "), (address, data.splitlines()[0])
    assert f"Call-ID: {token}@{ip}".encode() in data
    print(f"{host}:5060 {data.splitlines()[0].decode()}")
PY
    stop
done
cd /evidence
sha256sum configs/*.cfg *.listeners.txt *.sip-options.txt version.txt >validated-sha256.txt
sha256sum validated-sha256.txt
