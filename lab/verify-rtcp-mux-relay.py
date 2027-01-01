"""Verify optional RTCP multiplexing on an isolated RTPengine listener."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import secrets
import socket
import struct
import subprocess

from rtpengine_ng import exchange


FIXTURE = run_path(str(Path(__file__).with_name("verify-named-sip-listeners.py")))
HOST_A, RELAY, HOST_B = "192.168.56.10", "192.168.56.20", "192.168.56.30"
PORT_A, PORT_B = 21000, 21002

def sdp(host, port, mux):
    return "\r\n".join(("v=0", f"o=lab 1 1 IN IP4 {host}", "s=luminor-rtcp-mux",
        f"c=IN IP4 {host}", "t=0 0", f"m=audio {port} RTP/AVP 8", "a=rtpmap:8 PCMA/8000",
        "a=sendrecv", *(("a=rtcp-mux",) if mux else ()), ""))

def relay_port(sdp_body, *, mux):
    lines = sdp_body.splitlines()
    assert f"c=IN IP4 {RELAY}" in lines, sdp_body
    assert ("a=rtcp-mux" in lines) == mux, sdp_body
    line, = [item for item in lines if item.startswith("m=audio ")]
    return int(line.split()[1])

def ng(command, **fields):
    result = exchange({"command": command, **fields})
    assert result["result"] == "ok", result
    return result

def connect_udp(host, port):
    channel = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    channel.bind((host, port))
    channel.settimeout(1)
    return channel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rtpengine", help="Caminho do executável RTPengine")
    parser.add_argument("log", type=Path, help="Novo caminho para o log do relay")
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        raise SystemExit("run only in a disposable network namespace")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo" or "UP" in links[0]["flags"]:
        raise SystemExit("an unused network namespace is required")
    if args.log.exists() or args.log.is_symlink():
        raise SystemExit("pass a new log path")
    os.umask(0o077)
    for address in (HOST_A, RELAY, HOST_B):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    with ExitStack() as stack:
        process = FIXTURE["start"](stack, [args.rtpengine, "--config-file=none", "--foreground",
            "--table=-1", f"--interface={RELAY}", "--listen-ng=127.0.0.1:2223",
            "--port-min=20000", "--port-max=20199", "--delete-delay=0", "--log-stderr"], args.log)
        FIXTURE["wait_for_ng"](process)
        sockets = ((HOST_A, PORT_A), (HOST_A, PORT_A + 1), (HOST_B, PORT_B), (HOST_B, PORT_B + 1))
        a_rtp, a_rtcp, b_rtp, b_rtcp = [
            stack.enter_context(connect_udp(ip, port)) for ip, port in sockets
        ]
        for name, enabled, accepted in (("disabled", False, False), ("accepted", True, True), ("declined", True, False)):
            call_id = secrets.token_hex(16)
            fields = {"call-id": call_id, "from-tag": "alice"}
            offer_flags = {"rtcp-mux": ["offer", "demux"]} if enabled else {}
            offered = ng("offer", **fields, sdp=sdp(HOST_A, PORT_A, False), **offer_flags)["sdp"]
            toward_b = relay_port(offered, mux=enabled)
            answered = ng("answer", **fields, **{"to-tag": "bob"}, sdp=sdp(HOST_B, PORT_B, accepted))["sdp"]
            toward_a = relay_port(answered, mux=False)
            for seq in (1, 2):
                a_payload = struct.pack("!BBHII", 0x80, 8, seq, seq*160, 0x55667788) + b"A"*160
                b_payload = struct.pack("!BBHII", 0x80, 8, seq, seq*160, 0x22334455) + b"B"*160
                a_rtp.sendto(a_payload, (RELAY, toward_a))
                b_rtp.sendto(b_payload, (RELAY, toward_b))
                assert b_rtp.recvfrom(2048) == (a_payload, (RELAY, toward_b))
                assert a_rtp.recvfrom(2048) == (b_payload, (RELAY, toward_a))
            report_a = struct.pack("!BBHI", 0x80, 201, 1, 0x55667788)
            report_b = struct.pack("!BBHI", 0x80, 201, 1, 0x22334455)
            b_control, b_control_port = (b_rtp, toward_b) if accepted else (b_rtcp, toward_b + 1)
            a_rtcp.sendto(report_a, (RELAY, toward_a+1))
            b_control.sendto(report_b, (RELAY, b_control_port))
            assert b_control.recvfrom(2048) == (report_a, (RELAY, b_control_port))
            assert a_rtcp.recvfrom(2048) == (report_b, (RELAY, toward_a+1))
            ng("delete", **fields)
            assert not ng("list", limit=16)["calls"]
            print(json.dumps({"case": name, "offered_mux": enabled, "negotiated_mux": accepted,
                              "rtp": "bidirectional", "rtcp": "bidirectional", "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    main()
