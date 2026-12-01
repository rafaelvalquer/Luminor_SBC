"""Characterize codec CAC against a lab25.2 daemon in an isolated namespace."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

from rtpengine_ng import exchange, request


SBC = "192.168.56.20"
CALLER = ("192.168.56.40", 24000)
CALLEE = ("192.168.56.30", 24002)
CODECS = {0: "PCMU", 8: "PCMA"}
QUOTA_REASON = "Codec transcoding session limit reached"


def sdp(endpoint, payload, version):
    address, port = endpoint
    return (f"v=0\r\no=lab 1 {version} IN IP4 {address}\r\ns=codec transition\r\n"
            f"c=IN IP4 {address}\r\nt=0 0\r\nm=audio {port} RTP/AVP {payload}\r\n"
            f"a=rtpmap:{payload} {CODECS[payload]}/8000\r\n")


def negotiate(call_id, command, endpoint, payload, version, *, tagged=True, convert=False):
    data = {"command": command, "call-id": call_id, "from-tag": "caller",
            "supports": ["load limit"], "sdp": sdp(endpoint, payload, version)}
    if tagged:
        data["to-tag"] = "callee"
    if convert:
        data["codec"] = {"mask": ["PCMA"], "transcode": ["PCMU"]}
    return exchange(data)


def media_port(reply, expected_payload):
    if reply.get("result") != "ok":
        raise RuntimeError(f"negotiation failed: {reply}")
    port = re.search(rf"(?m)^m=audio (\d+) RTP/AVP {expected_payload}\r?$", reply["sdp"])
    if not port or not 20000 <= int(port[1]) <= 20199:
        raise RuntimeError(f"missing anchored audio with PT{expected_payload}: {reply}")
    if f"c=IN IP4 {SBC}\r\n" not in reply["sdp"]:
        raise RuntimeError(f"incorrect relay address in SDP: {reply}")
    return int(port[1])


def query_transcoding(call_id):
    query = exchange({"command": "query", "call-id": call_id})
    if query["result"] != "ok" or len(query["tags"]) != 2:
        raise RuntimeError(f"expected a two-party session: {query}")
    return sorted("transcoding" in media["flags"] for tag in query["tags"].values() for media in tag["medias"])


def send_rtp(endpoint, port, *, payload, seq, ssrc):
    samples = bytes((0xD5 if payload == 8 else 0xFF,)) * 160
    endpoint.sendto(struct.pack("!BBHII", 0x80, payload, seq, seq * 160, ssrc) + samples, (SBC, port))


def check_rtp(caller, callee, caller_port, callee_port, callee_payload, iteration):
    first_seq = iteration * 20 + 1
    for seq in range(first_seq, first_seq + 10):
        send_rtp(caller, caller_port, payload=8, seq=seq, ssrc=0x4C414231)
        send_rtp(callee, callee_port, payload=callee_payload, seq=seq, ssrc=0x4C414232)
        time.sleep(.02)
    counts = []
    for endpoint, relay_port, payload in ((caller, caller_port, 8), (callee, callee_port, callee_payload)):
        seen = set()
        endpoint.settimeout(.15)
        while True:
            try:
                packet, source = endpoint.recvfrom(4096)
            except TimeoutError:
                break
            if source != (SBC, relay_port) or len(packet) < 12 or packet[0] >> 6 != 2:
                raise RuntimeError(f"unexpected RTP sender or packet: {source}, {packet[:12].hex()}")
            sequence = struct.unpack_from("!H", packet, 2)[0]
            if packet[1] & 0x7F != payload or sequence in seen:
                raise RuntimeError(f"wrong forwarded RTP payload or duplicate sequence: {packet[:12].hex()}")
            seen.add(sequence)
        if len(seen) < 5:
            raise RuntimeError(f"too few forwarded RTP packets for PT{payload}: {len(seen)}")
        counts.append(len(seen))
    return counts


def teardown(call_id, expected=()):
    reply = exchange({"command": "delete", "call-id": call_id, "from-tag": "caller", "delete delay": 0})
    if reply.get("result") != "ok" or sorted(request("list")["calls"]) != sorted(expected):
        raise RuntimeError(f"media cleanup failed for {call_id}: {reply}")


def run():
    if request("list")["calls"]:
        raise RuntimeError("the characterization requires an empty relay with one codec slot")
    with ExitStack() as gates:
        sockets = [gates.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in (CALLER, CALLEE)]
        caller, callee = sockets
        caller.bind(CALLER)
        callee.bind(CALLEE)

        def exchange_media(call_id, stage, callee_payload, *, tagged=True, convert=False, implicit=False):
            offer_payload = 8 if not convert else 0
            callee_port = media_port(negotiate(call_id, "offer", CALLER, 8, stage, tagged=tagged, convert=convert),
                                     offer_payload)
            caller_port = media_port(negotiate(call_id, "answer", CALLEE, callee_payload, stage), 8)
            effective = callee_payload == 0
            if query_transcoding(call_id) != [effective, effective]:
                raise RuntimeError(f"RTPengine did not distinguish bridge and transcoding for {call_id}")
            counts = check_rtp(caller, callee, caller_port, callee_port, callee_payload, stage)
            print(json.dumps({"stage": stage, "call": call_id, "rtp_payload": [8, callee_payload],
                              "received": counts, "transcoding": effective, "implicit": implicit}))

        call_id = "p2-codec-transition"
        exchange_media(call_id, 1, 8, tagged=False)
        exchange_media(call_id, 2, 0, convert=True)
        exchange_media(call_id, 3, 8)
        probe = "p2-codec-slot-probe"
        rejected = negotiate(probe, "offer", CALLER, 8, 4, tagged=False, convert=True)
        if rejected.get("result") != "load limit" or rejected.get("message") != QUOTA_REASON:
            raise RuntimeError(f"expected lab25.2 to retain its reservation on a confirmed bridge: {rejected}")
        if request("list")["calls"] != [call_id] or query_transcoding(call_id) != [False, False]:
            raise RuntimeError("the live bridge was altered by rejecting a second offer")
        print(json.dumps({"case": "bridge-reservation-retained", "reply": rejected}))
        teardown(call_id)

        call_id = "p2-codec-implicit"
        exchange_media(call_id, 5, 0, tagged=False, implicit=True)
        media_port(negotiate(probe, "offer", CALLER, 8, 6, tagged=False, convert=True), 0)
        media_port(negotiate(probe, "answer", CALLEE, 0, 6), 8)
        if query_transcoding(probe) != [True, True] or query_transcoding(call_id) != [True, True]:
            raise RuntimeError("baseline did not produce two simultaneously transcoding sessions")
        print(json.dumps({"case": "implicit-transcoding-bypasses-quota", "effective_calls": [call_id, probe],
                          "configured_limit": 1}))
        teardown(probe, (call_id,))
        teardown(call_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        parser.exit(1, "Use an isolated loopback-only network namespace\n")
    run()


if __name__ == "__main__":
    main()
