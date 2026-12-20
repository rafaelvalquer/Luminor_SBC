"""Exercise W2 transaction boundaries against the isolated packaged daemon."""

import os
import runpy
import socket
import subprocess
from contextlib import ExitStack
from pathlib import Path
from queue import Queue

if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
        or len(subprocess.check_output(["ip", "-o", "link", "show"]).splitlines()) != 1
        or any(subprocess.check_output(["ip", family, "route", "show", "default"]).strip()
               for family in ("-4", "-6"))):
    raise SystemExit("Use an isolated loopback-only network namespace")

fixture = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-direction.py")))
exchange, signal = fixture["exchange"], fixture["signal"]
call = fixture["CALL"]
refusal = "Codec defer is unavailable with RTCP window observation"
assert fixture["request"]("list")["calls"] == []
unallocated = {**signal("offer", 1, initial=True), "codec-defer": 1}
assert exchange(unallocated)["error-reason"] == refusal
assert fixture["request"]("list")["calls"] == []
for side in (0, 1):
    assert exchange(signal("offer", 1, initial=True))["result"] == "ok"
    answered = exchange(signal("answer", 1))
    epoch = answered["luminor_rtcp_answer"]["epoch"]
    ports, reservation = fixture["rtp_ports"]()
    deferred = {**signal("offer", 2, side=side), "codec-defer": 1}
    assert exchange(deferred)["error-reason"] == refusal
    assert exchange({"command": "query", "call-id": call})["luminor_rtcp_epoch"] == epoch
    assert fixture["rtp_ports"]() == (ports, reservation)
    with ExitStack() as stack:
        endpoints = []
        for address in fixture["ENDPOINTS"]:
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            sock.bind(address)
            sock.setblocking(False)
            endpoints.append(sock)
        received = [set(), set()]
        fixture["pump"](endpoints, ports, Queue(), received, end=11)
        assert [len(packets) for packets in received] == [10, 10], received
    abort = {"command": "codec abort", "call-id": call, "from-tag": fixture["TAGS"][side],
             "to-tag": fixture["TAGS"][1 - side], "codec-transaction": 3}
    assert exchange(abort)["error-reason"] == refusal
    assert exchange({"command": "query", "call-id": call})["luminor_rtcp_epoch"] == epoch
    assert fixture["rtp_ports"]() == (ports, reservation)
    ordinary = exchange(signal("offer", 3, side=side))
    cut = ordinary["luminor_rtcp_offer"]
    assert cut["previous_epoch"] == epoch and cut["epoch"] > epoch
    receipt = exchange(signal("answer", 3, side=side))["luminor_rtcp_answer"]
    assert receipt["epoch"] > cut["epoch"]
    assert receipt["from_tag"] == fixture["TAGS"][side] and receipt["to_tag"] == fixture["TAGS"][1 - side]
    deleted = exchange({"command": "delete", "call-id": call, "delete delay": 0})
    assert deleted["luminor_rtcp_closed_sec"] > 0 and fixture["request"]("list")["calls"] == []
print("PASS W2 with ordinary NG and quota in both directions; deferred refused before mutation; 40 RTP packets and zero sessions")
