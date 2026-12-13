"""Measure established RTP while an accepted NG offer awaits a final answer."""

import json
import os
import secrets
import socket
import struct
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from queue import Queue

from rtpengine_ng import exchange, request


CALL = "pending-direction-continuity"
TAGS = ("caller", "callee")
ENDPOINTS = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
RELAY = "192.168.56.20"
FRAMES = 144
PAYLOAD = b"\xd5" * 160


def signal(command, generation, *, side=0, direction="sendrecv", initial=False):
    address, port = ENDPOINTS[side ^ (command == "answer")]
    fields = {
        "command": command, "call-id": CALL, "from-tag": TAGS[side], "codec-transaction": generation,
        "codec-final": int(command == "answer"),
        "replace": ["origin", "session-connection"],
        "sdp": "\r\n".join(("v=0", f"o=test 7 {generation} IN IP4 {address}", "s=pending direction",
                            f"c=IN IP4 {address}", "t=0 0", f"m=audio {port} RTP/AVP 8",
                            "a=rtpmap:8 PCMA/8000", f"a={direction}", "")),
    }
    if not initial:
        fields["to-tag"] = TAGS[1 - side]
    return fields


def rtp_ports():
    reply = exchange({"command": "query", "call-id": CALL, "codec-reservation": 1})
    return tuple(next(stream["local port"] for stream in reply["tags"][tag]["medias"][0]["streams"]
                      if "RTP" in stream["flags"]) for tag in TAGS), reply["codec-reservation"]


def replay_after_dropping_reply(fields):
    cookie = secrets.token_hex(12).encode("ascii")
    wire = cookie + b" " + json.dumps(fields, separators=(",", ":")).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as control:
        control.settimeout(1)
        control.connect(("127.0.0.1", 2223))
        control.send(wire)
        dropped = control.recv(65535)
        control.send(wire)
        replay = control.recv(65535)
    assert dropped == replay
    reply_cookie, separator, data = replay.partition(b" ")
    assert reply_cookie == cookie and separator
    result = json.loads(data)
    assert result["result"] == "ok" and result["codec-transaction"] == fields["codec-transaction"], result
    return result


def pump(sockets, ports, progress, received, start=1, end=FRAMES + 1):
    for seq in range(start, end):
        for side, endpoint in enumerate(sockets):
            header = struct.pack("!BBHII", 0x80, 8, seq, seq * 160, 0x417000 + side)
            endpoint.sendto(header + PAYLOAD, (RELAY, ports[side]))
        time.sleep(0.02)
        for side, endpoint in enumerate(sockets):
            while True:
                try:
                    packet, source = endpoint.recvfrom(2048)
                except BlockingIOError:
                    break
                _, payload_type, sequence, timestamp, ssrc = struct.unpack_from("!BBHII", packet)
                assert source == (RELAY, ports[side]), source
                assert payload_type == 8 and timestamp == sequence * 160 and ssrc == 0x417000 + (1 - side)
                assert packet[12:] == PAYLOAD and sequence not in received[side]
                received[side].add(sequence)
        if seq in (24, 48, 72, 96):
            progress.put(seq)


def check_rtcp(ports):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
        for index, (endpoint, (address, port)) in enumerate(zip(sockets, ENDPOINTS, strict=True)):
            endpoint.bind((address, port + 1))
            endpoint.settimeout(1)
            report = struct.pack("!BBHI", 0x80, 201, 1, 0x481000 + index)
            endpoint.sendto(report, (RELAY, ports[index] + 1))
        for index, endpoint in enumerate(sockets):
            packet, source = endpoint.recvfrom(2048)
            assert source == (RELAY, ports[index] + 1)
            assert packet == struct.pack("!BBHI", 0x80, 201, 1, 0x481000 + (1 - index)), packet.hex()


def check(side):
    assert request("list")["calls"] == []
    for command in ("offer", "answer"):
        assert exchange(signal(command, 1, initial=command == "offer"))["result"] == "ok"
    ports, reservation = rtp_ports()
    check_rtcp(ports)
    received = [set(), set()]
    progress = Queue()
    with ExitStack() as stack:
        endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in ENDPOINTS]
        for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
            endpoint.bind(address)
            endpoint.setblocking(False)
        with ThreadPoolExecutor(max_workers=1) as executor:
            packets = executor.submit(pump, endpoints, ports, progress, received)
            assert progress.get(timeout=2) == 24
            offer = {**signal("offer", 2, side=side, direction="sendonly"), "codec-defer": 1}
            cached = replay_after_dropping_reply(offer)
            assert exchange(offer) == cached and cached["codec-phase"] == "prepared"
            legacy_offer = {key: value for key, value in offer.items() if key != "codec-defer"}
            assert "error-reason" in exchange(legacy_offer)
            assert "error-reason" in exchange({**offer, "codec-defer": 0})
            changed = exchange({**offer, "replace": ["origin-full"]})
            assert changed.get("error-reason") == "Codec direction request differs from its pending offer", changed
            assert rtp_ports() == (ports, reservation)
            assert progress.get(timeout=2) == 48
            abort_request = {"command": "codec abort", "call-id": CALL, "from-tag": TAGS[side],
                             "to-tag": TAGS[1 - side], "codec-transaction": 2}
            wrong_tags = {**abort_request, "to-tag": "unrelated"}
            assert "error-reason" in exchange(wrong_tags)
            abort = exchange(abort_request)
            assert exchange(abort_request) == abort
            assert (abort["result"] == "ok" and abort["codec-transaction"] == 2
                    and abort["codec-phase"] == "aborted" and "sdp" not in abort), abort
            assert rtp_ports() == (ports, reservation)
            assert progress.get(timeout=2) == 72
            next_offer = signal("offer", 3, side=side, direction="sendonly")
            next_offer["codec-defer"] = 1
            extra_bandwidth = next_offer["sdp"].replace("t=0 0", "b=AS:90\r\nt=0 0")
            assert "error-reason" in exchange({**next_offer, "sdp": extra_bandwidth})
            changed_name = next_offer["sdp"].replace("s=pending direction\r\n", "s=pending direction \r\n")
            assert "error-reason" in exchange({**next_offer, "sdp": changed_name})
            invalid_origin = next_offer["sdp"].replace("o=test 7 3 ", "o=test 7 invalid ")
            assert "error-reason" in exchange({**next_offer, "sdp": invalid_origin})
            later = exchange(next_offer)
            assert (later["result"] == "ok" and later["codec-phase"] == "prepared"
                    and later["codec-transaction"] == 3), later
            assert rtp_ports() == (ports, reservation)
            origin = later["sdp"].splitlines()[1].split()
            assert int(origin[2]) == 3 and origin[-1] == RELAY, later
            assert progress.get(timeout=2) == 96
            final_request = signal("answer", 3, side=side, direction="recvonly")
            invalid = exchange(signal("answer", 3, side=side))
            assert invalid.get("error-reason") == "SDP answer direction does not match the deferred offer", invalid
            assert "error-reason" in exchange({**final_request, "codec-final": 0})
            assert "error-reason" in exchange({**final_request, "codec-defer": 1})
            final = replay_after_dropping_reply(final_request)
            assert exchange(final_request) == final
            changed = exchange({**final_request, "replace": ["origin-full"]})
            assert changed.get("error-reason") == "Codec direction request differs from its receipt", changed
            assert final["codec-phase"] == "committed" and final["codec-final"] == 1, final
            assert rtp_ports() == (ports, reservation)
            packets.result()

        resume = exchange({**signal("offer", 4, side=side), "codec-defer": 1})
        assert resume.get("codec-phase") == "prepared", resume
        resumed = exchange(signal("answer", 4, side=side))
        assert resumed.get("codec-phase") == "committed", resumed
        assert rtp_ports() == (ports, reservation)
        pump(endpoints, ports, progress, received, start=FRAMES + 1, end=FRAMES + 11)
        unseen_abort = {"command": "codec abort", "call-id": CALL, "from-tag": TAGS[side],
                        "to-tag": TAGS[1 - side], "codec-transaction": 5}
        rejected = exchange({**unseen_abort, "to-tag": "unrelated"})
        assert "error-reason" in rejected, rejected
        discarded = exchange(unseen_abort)
        assert discarded.get("codec-phase") == "aborted" and exchange(unseen_abort) == discarded, discarded
        delayed = exchange({**signal("offer", 5, side=side, direction="sendonly"), "codec-defer": 1})
        assert "error-reason" in delayed, delayed
        assert rtp_ports() == (ports, reservation)
        pump(endpoints, ports, progress, received, start=FRAMES + 11, end=FRAMES + 21)

    check_rtcp(ports)
    pending = exchange({**signal("offer", 6, side=side, direction="sendonly"), "codec-defer": 1})
    assert pending.get("codec-phase") == "prepared", pending
    reply = exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
    assert reply["result"] == "ok" and request("list")["calls"] == [], reply
    windows = {
        "before": range(4, 24),
        "pending_abort": range(28, 48),
        "after_abort": range(52, 72),
        "pending_accept": range(76, 96),
        "after_final": range(104, 144),
        "after_resume": range(FRAMES + 1, FRAMES + 11),
        "after_abort_before_prepare": range(FRAMES + 11, FRAMES + 21),
    }
    counts = {name: [len(set(sequences) & side) for side in received] for name, sequences in windows.items()}
    assert counts == {
        "before": [20, 20],
        "pending_abort": [20, 20],
        "after_abort": [20, 20],
        "pending_accept": [20, 20],
        "after_final": [40, 0] if side else [0, 40],
        "after_resume": [10, 10],
        "after_abort_before_prepare": [10, 10],
    }, counts
    print(json.dumps({"rtp_by_window": counts, "ports": ports, "calls_remaining": 0,
                      "cached_offer_and_final_replies": True, "fresh_cookie_offer_abort_and_final_match": True,
                      "changed_options_rejected": True, "rtcp_preserved": True, "offerer": TAGS[side]}))


if __name__ == "__main__":
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        raise SystemExit("Use an isolated loopback-only network namespace")
    for side in (0, 1):
        check(side)
