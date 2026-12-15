"""Check SDP and RTP across the VM's isolated advertised-address translation."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

from rtpengine_ng import exchange


LOCAL = "192.0.2.20"
ADVERTISED = "198.51.100.20"
ENDPOINTS = (("198.51.100.30", 21000), ("198.51.100.31", 22000))
CTL = "/opt/luminor/sbc/bin/luminorctl"
FRAMES = 60
CALL = {"call-id": "cli-advertisement-nat-fixture", "from-tag": "left"}


def ng(command, **values):
    reply = exchange({"command": command, **values})
    assert reply["result"] == "ok", (command, reply.get("result"))
    return reply


def cli(area, *args):
    result = subprocess.run([CTL, "--json", *area, *args], capture_output=True, text=True, timeout=10)
    assert result.returncode in ({0, 1} if area == ["doctor"] else {0}), (result.returncode, result.stderr)
    return json.loads(result.stdout)


def check_cli(path):
    args = ("--media-config", str(path))
    report = cli(["network", "check"], *args)
    expected = report["media_declarations"]
    row, = expected["interfaces"]
    assert expected["advertised_overrides"] == 1 and report["nat"] is None
    assert row["name"] == "wan" and row["local_address"] == LOCAL and row["advertised_address"] == ADVERTISED
    assert row["in_local_inventory"] is True and row["in_ng_inventory"] is True
    assert not any(address["address"] == ADVERTISED
                   for link in report["inventory"]["interfaces"] for address in link["addresses"])
    check, = (row for row in cli(["doctor"], *args)["checks"] if row["id"] == "media-advertisement-config")
    assert check["result"] == "PASS"
    assert check["evidence"]["interfaces"][0]["advertised_address"] == ADVERTISED


def sdp(endpoint):
    ip, port = endpoint
    return (f"v=0\r\no=- 1 1 IN IP4 {ip}\r\ns=CLI NAT\r\nc=IN IP4 {ip}\r\nt=0 0\r\n"
            f"m=audio {port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=sendrecv\r\n")


def advertised_endpoint(reply):
    body = reply["sdp"]
    assert re.search(r"^c=IN IP4 198\.51\.100\.20\r?$", body, re.M), body
    match = re.search(r"^m=audio (\d+) RTP/AVP 8\r?$", body, re.M)
    assert match and 31200 <= int(match[1]) <= 31299, body
    return ADVERTISED, int(match[1])


def packet(frame, side):
    return struct.pack("!BBHII", 0x80, 8, frame, frame * 160, side + 1) + bytes([33 * (side + 1)]) * 160


def verify(work, namespace):
    if namespace != "/run/netns/luminor-cli-nat-client":
        raise SystemExit("NAT fixture requires its dedicated client namespace")
    with ExitStack() as stack:
        origin = stack.enter_context(Path("/proc/self/ns/net").open("rb"))
        outside = stack.enter_context(Path(namespace).open("rb"))
        if os.fstat(origin.fileno()).st_ino == os.fstat(outside.fileno()).st_ino:
            raise SystemExit("NAT fixture requires an isolated client namespace")
        os.setns(outside.fileno(), os.CLONE_NEWNET)
        try:
            clients = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
            for sock, address in zip(clients, ENDPOINTS, strict=True):
                sock.bind(address)
                sock.settimeout(2)
        finally:
            os.setns(origin.fileno(), os.CLONE_NEWNET)
        for _ in range(10):
            try:
                if exchange({"command": "ping"}).get("result") == "pong":
                    break
            except OSError:
                pass
            time.sleep(.1)
        else:
            raise RuntimeError("the fixture NG endpoint did not become ready")
        check_cli(work / "rtpengine.conf")
        offer = ng("offer", **CALL, sdp=sdp(ENDPOINTS[0]))
        try:
            answer = ng("answer", **CALL, **{"to-tag": "right"}, sdp=sdp(ENDPOINTS[1]))
            routes = (advertised_endpoint(answer), advertised_endpoint(offer))
            assert routes[0] != routes[1]
            for frame in range(FRAMES):
                for side, sock in enumerate(clients):
                    sock.sendto(packet(frame, side), routes[side])
                time.sleep(.02)
            for side, sock in enumerate(clients):
                for frame in range(FRAMES):
                    received, source = sock.recvfrom(2048)
                    assert source == routes[side] and received == packet(frame, 1 - side), (side, frame, source)
        finally:
            ng("delete", **CALL)
        assert ng("list")["calls"] == []
    print("PASS NAT: declared override shown, SDP advertised on both legs, RTP from mapped IP, session removed")


if __name__ == "__main__":
    marker = Path("/etc/luminor-cli-vm-fixture")
    if not marker.is_file() or marker.read_text().strip() != "luminor-cli-v2":
        raise SystemExit("NAT fixture requires the disposable CLI guest")
    if subprocess.check_output(["systemd-detect-virt", "--vm"], text=True, timeout=5).strip() != "qemu":
        raise SystemExit("NAT fixture requires QEMU")
    verify(Path(sys.argv[1]), sys.argv[2])
