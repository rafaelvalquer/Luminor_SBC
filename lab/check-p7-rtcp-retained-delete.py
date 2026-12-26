"""Check W2 receipt replay and RTP retention in a disposable NG fixture."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Queue
import runpy
import secrets
import socket
import struct
import subprocess
import sys
import time

from rtpengine_ng import exchange, request


def guard():
    isolated = (Path("/.dockerenv").exists()
                or os.stat("/proc/self/ns/net").st_ino != os.stat("/proc/1/ns/net").st_ino)
    assert isolated
    assert [p.name for p in Path("/sys/class/net").iterdir()] == ["lo"]
    for family in ("-4", "-6"):
        assert not subprocess.check_output(["ip", family, "route", "show", "default"]).strip()


def stamp(data, seconds, microseconds):
    return data[seconds] * 1_000_000 + data[microseconds]


def cutoff(response, opened):
    assert response["result"] == "ok" and "warning" not in response
    assert response["luminor_rtcp_epoch"] == opened["epoch"]
    assert response["luminor_rtcp_generation"] == opened["generation"]
    assert stamp(response, "created", "created_us") == stamp(opened, "created_sec", "created_usec")
    boundary = stamp(response, "luminor_rtcp_closed_sec", "luminor_rtcp_closed_usec")
    assert boundary > stamp(opened, "observed_sec", "observed_usec")
    return boundary


def duplicate(message):
    cookie = secrets.token_hex(12).encode("ascii")
    payload = cookie + b" " + json.dumps(message, separators=(",", ":")).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        control.settimeout(2)
        control.connect(("127.0.0.1", 2223))
        control.send(payload)
        missed_reply = control.recv(65535)
        control.send(payload)
        retry = control.recv(65535)
    assert missed_reply == retry and retry.startswith(cookie + b" ")
    return json.loads(retry[len(cookie) + 1:])


def main(hep_path):
    guard()
    here = Path(__file__).parent
    fixture = runpy.run_path(str(here / "check-p2-deferred-direction.py"))
    chunks = runpy.run_path(str(here / "check-p7-rtcp-hep.py"))["chunks"]
    signal, endpoints, relay = (fixture[key] for key in ("signal", "ENDPOINTS", "RELAY"))

    def establish(call, generation):
        assert exchange(signal("offer", generation, initial=True, call=call))["result"] == "ok"
        return exchange(signal("answer", generation, call=call))["luminor_rtcp_answer"]

    def rtp(sockets, ports, start):
        seen = [set(), set()]
        fixture["pump"](sockets, ports, Queue(), seen, start=start, end=start + 8)
        assert [len(sequences) for sequences in seen] == [8, 8]

    def reports(sockets, hep, ports):
        for side, sock in enumerate(sockets):
            packet = struct.pack("!BBHI", 0x80, 201, 1, 0x417000 + side)
            sock.sendto(packet, (relay, ports[side] + 1))
        captured = []
        for _ in sockets:
            fields = chunks(hep.recv(65535))
            assert int.from_bytes(fields[12], "big") == 271
            path = json.loads(fields[15])["luminor_path"]
            when = int.from_bytes(fields[9], "big") * 1_000_000 + int.from_bytes(fields[10], "big")
            captured.append((path["epoch"], when))
        for sock in sockets:
            sock.recvfrom(2048)
        return captured

    assert request("list")["calls"] == []
    call = "w2-retained-terminal"
    terminal = {"command": "delete", "call-id": call, "to-tag": fixture["TAGS"][1]}
    with ExitStack() as stack:
        hep = stack.enter_context(socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM))
        hep.bind(hep_path)
        hep.settimeout(3)
        sockets, rtcp = [], []
        for address, port in endpoints:
            source = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            source.bind((address, port))
            source.setblocking(False)
            sockets.append(source)
            report = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            report.bind((address, port + 1))
            report.settimeout(2)
            rtcp.append(report)
        opened = establish(call, 1)
        ports, _ = fixture["rtp_ports"](call)
        rtp(sockets, ports, 1)
        before = reports(rtcp, hep, ports)
        terminal_start = time.monotonic()
        closed = cutoff(duplicate(terminal), opened)
        assert all(epoch == opened["epoch"] and when < closed for epoch, when in before)
        assert call in request("list")["calls"]
        rtp(sockets, ports, 9)
        retained = exchange({"command": "query", "call-id": call})
        retained_epoch = retained["luminor_rtcp_epoch"]
        assert "luminor_rtcp_closed_sec" not in retained and "luminor_rtcp_closed_usec" not in retained
        assert retained_epoch > opened["epoch"]
        assert cutoff(exchange(terminal), opened) == closed
        assert exchange({"command": "query", "call-id": call})["luminor_rtcp_epoch"] == retained_epoch
        time.sleep(1.05)
        after = reports(rtcp, hep, ports)
        assert all(epoch == retained_epoch and when > closed for epoch, when in after)
        deadline = terminal_start + 9
        while call in request("list")["calls"]:
            assert time.monotonic() < deadline, "retained call did not expire"
            time.sleep(.2)
        assert time.monotonic() - terminal_start >= 2.5, "retention was shortened"

    reopened = establish(call, 1)
    assert (reopened["created_sec"], reopened["created_usec"]) != (opened["created_sec"], opened["created_usec"])
    assert reopened["epoch"] > retained_epoch
    tagged = exchange({**terminal, "from-tag": fixture["TAGS"][0], "delete-delay": 0})
    assert tagged["result"] == "ok" and "luminor_rtcp_closed_sec" not in tagged
    assert request("list")["calls"] == []

    active = establish(call, 1)
    first_cut = cutoff(exchange(terminal), active)
    resumed = establish(call, 2)
    assert stamp(resumed, "created_sec", "created_usec") == stamp(active, "created_sec", "created_usec")
    assert resumed["epoch"] > active["epoch"]
    assert cutoff(exchange({**terminal, "delete-delay": 0}), resumed) > first_cut
    assert request("list")["calls"] == []
    active = establish(call, 1)
    cutoff(exchange(terminal), active)
    tagged = exchange({**terminal, "from-tag": fixture["TAGS"][0]})
    assert tagged["result"] == "ok" and "luminor_rtcp_closed_sec" not in tagged
    cleanup = exchange({**terminal, "delete-delay": 0})
    assert cleanup["result"] == "ok" and "luminor_rtcp_closed_sec" not in cleanup
    assert request("list")["calls"] == []
    print("PASS retained DELETE replay, RTP and RTCP after cut, expiry, recreation, tagged DELETE and resume")


if __name__ == "__main__":
    main(sys.argv[1])
