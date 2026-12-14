"""Verify codec transitions and repacketization in an isolated namespace."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Queue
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


def send_rtp(endpoint, port, *, payload, seq, ssrc, sample_count=160):
    samples = bytes((0xD5 if payload == 8 else 0xFF,)) * sample_count
    header = struct.pack("!BBHII", 0x80, payload, seq, seq * sample_count, ssrc)
    endpoint.sendto(header + samples, (SBC, port))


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


def check_invalid_dialogue():
    call_id = "p2-invalid-dialogue"
    if request("list")["calls"]:
        raise RuntimeError("the dialogue test requires an empty relay")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as callee:
        caller.bind(CALLER)
        callee.bind(CALLEE)
        try:
            callee_port = media_port(negotiate(call_id, "offer", CALLER, 8, 1, tagged=False), 8)
            caller_port = media_port(negotiate(call_id, "answer", CALLEE, 8, 1), 8)
            previous = check_rtp(caller, callee, caller_port, callee_port, 8, 1)
            rejected = exchange({"command": "offer", "call-id": call_id, "from-tag": "caller",
                                 "to-tag": "caller", "sdp": sdp(CALLER, 8, 2)})
            if rejected.get("result") != "error" or rejected.get("error-reason") != "Invalid dialogue association":
                raise RuntimeError(f"expected an invalid dialogue error: {rejected}")
            if request("list")["calls"] != [call_id] or query_transcoding(call_id) != [False, False]:
                raise RuntimeError("the rejected offer changed the active dialogue")
            current = check_rtp(caller, callee, caller_port, callee_port, 8, 2)
            print(json.dumps({"case": "invalid-dialogue-preserved", "before": previous, "after": current}))
        finally:
            if call_id in request("list")["calls"]:
                teardown(call_id)


def check_repacketization():
    call_id = "p2-repacketization"
    if request("list")["calls"]:
        raise RuntimeError("the repacketization test requires an empty relay")
    with ExitStack() as stack:
        caller, callee = [
            stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in (CALLER, CALLEE)
        ]
        caller.bind(CALLER)
        callee.bind(CALLEE)
        offer = exchange({
            "command": "offer", "call-id": call_id, "from-tag": "caller",
            "sdp": sdp(CALLER, 8, 1) + "a=ptime:20\r\n", "ptime": 40, "ptime-reverse": 20,
        })
        callee_port = media_port(offer, 8)
        answer = exchange({
            "command": "answer", "call-id": call_id, "from-tag": "caller", "to-tag": "callee",
            "sdp": sdp(CALLEE, 8, 1) + "a=ptime:40\r\n",
        })
        caller_port = media_port(answer, 8)
        if "a=ptime:40\r\n" not in offer["sdp"] or "a=ptime:20\r\n" not in answer["sdp"]:
            raise RuntimeError("expected outbound SDP to preserve the requested ptime in each direction")
        if query_transcoding(call_id) != [True, True]:
            raise RuntimeError("expected PCMA repacketization to use handlers in both directions")
        for index in range(8):
            send_rtp(caller, caller_port, payload=8, seq=100 + index, ssrc=0x4C414231)
            if index % 2 == 0:
                send_rtp(callee, callee_port, payload=8, seq=100 + index // 2, ssrc=0x4C414232, sample_count=320)
            time.sleep(.02)
        for endpoint, port, count, size in ((caller, caller_port, 8, 160), (callee, callee_port, 4, 320)):
            endpoint.settimeout(.2)
            first = None
            for index in range(count):
                packet, source = endpoint.recvfrom(2048)
                if source != (SBC, port) or len(packet) != 12 + size or packet[0] != 0x80 or packet[1] & 0x7F != 8:
                    raise RuntimeError(f"unexpected repacketized RTP at {endpoint.getsockname()}")
                sequence, timestamp, ssrc = struct.unpack_from("!HII", packet, 2)
                if first is None:
                    first = sequence, timestamp, ssrc
                if (sequence, timestamp, ssrc) != ((first[0] + index) % 2**16,
                                                    (first[1] + index * size) % 2**32, first[2]):
                    raise RuntimeError("unexpected repacketized sequence, timestamp or SSRC")
            try:
                endpoint.recvfrom(2048)
            except TimeoutError:
                pass
            else:
                raise RuntimeError("received more repacketized packets than expected")
        teardown(call_id)
    print(json.dumps({"case": "repacketization", "codec": "PCMA", "packets": [8, 4], "ptime_ms": [20, 40]}))


def check_bridge_codec_swap(deferred=False, fault_leg=None):
    call_id = "p2-bridge-codec-swap"
    if fault_leg:
        call_id += f"-fault-{fault_leg}"
    endpoints = (CALLER, CALLEE)
    quota = dict.fromkeys(("pcma-to-g729", "pcmu-to-g729", "g729-to-pcma", "g729-to-pcmu"), 0)
    if request("list")["calls"]:
        raise RuntimeError("the bridge codec swap requires an empty relay")
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in endpoints]
        rtcp = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in endpoints]
        for endpoint, report_socket, address in zip(sockets, rtcp, endpoints, strict=True):
            endpoint.bind(address)
            endpoint.settimeout(1)
            report_socket.bind((address[0], address[1] + 1))
            report_socket.settimeout(1)

        def state():
            q = exchange({"command": "query", "call-id": call_id, "codec-usage": 1, "codec-reservation": 1})
            assert q["codec-usage"] == q["codec-reservation"] == quota, q
            return [[stream["local port"] for stream in q["tags"][tag]["medias"][0]["streams"]]
                    for tag in ("caller", "callee")]

        def verify_media(pt, first_seq, progress=None):
            for seq in range(first_seq, first_seq + 20):
                sent_at = time.monotonic()
                sent = []
                for side, endpoint in enumerate(sockets):
                    packet = struct.pack("!BBHII", 0x80, pt, seq, 160 * seq, 0x4C414231 + side)
                    packet += bytes(((seq + side * 41) % 256,)) * 160
                    endpoint.sendto(packet, (SBC, ports[side][0]))
                    sent.append(packet)
                for side, endpoint in enumerate(sockets):
                    packet, source = endpoint.recvfrom(2048)
                    assert source == (SBC, ports[side][0]) and packet == sent[1 - side], (source, pt, seq)
                if progress is not None:
                    if seq - first_seq in (4, 15):
                        progress.put(sent_at)
                    time.sleep(.02)
            reports = [struct.pack("!BBHI", 0x80, 201, 1, 0x4C414231 + side) for side in range(2)]
            for side, endpoint in enumerate(rtcp):
                endpoint.sendto(reports[side], (SBC, ports[side][1]))
            for side, endpoint in enumerate(rtcp):
                packet, source = endpoint.recvfrom(2048)
                assert source == (SBC, ports[side][1]) and packet == reports[1 - side], (source, packet)

        ports = None
        previous_pt = None
        points = (8, 0, 8) if deferred else (8, 0)
        try:
            for generation, pt in enumerate(points, 1):
                replies = []
                for side, (command, address) in enumerate(zip(("offer", "answer"), endpoints, strict=True)):
                    data = {
                        "command": command, "call-id": call_id, "from-tag": "caller",
                        "codec-transaction": generation, "codec-final": side,
                        "sdp": sdp(address, pt, generation),
                    }
                    if side or generation > 1:
                        data["to-tag"] = "callee"
                    if deferred and generation > 1 and not side:
                        data["codec-defer"] = 1
                    if deferred and generation == 2 and side:
                        invalid = exchange({**data, "sdp": sdp(address, previous_pt, generation)})
                        assert invalid.get("error-reason") == "SDP answer codec does not match the deferred offer", invalid
                        assert state() == ports
                    if fault_leg and generation == 2 and side:
                        progress = Queue()
                        with ThreadPoolExecutor(max_workers=1) as executor:
                            stream = executor.submit(verify_media, previous_pt, generation * 60 + 20, progress)
                            progress.get(timeout=3)
                            rejected = exchange(data)
                            rejected_at = time.monotonic()
                            assert rejected.get("error-reason") == "Could not commit bridge codecs", rejected
                            assert state() == ports
                            assert progress.get(timeout=3) > rejected_at, "RTP must continue after the NG rejection"
                            stream.result()
                    reply = exchange(data)
                    replies.append(media_port(reply, pt))
                    if deferred and generation > 1:
                        phase = "committed" if side else "prepared"
                        assert reply["codec-phase"] == phase and reply["codec-transaction"] == generation, reply
                        assert exchange(data) == reply
                        if not side:
                            assert state() == ports
                            verify_media(previous_pt, generation * 60)
                prior_ports, ports = ports, state()
                assert [pair[0] for pair in ports] == replies[::-1], (ports, replies)
                assert prior_ports is None or ports == prior_ports, (ports, prior_ports)
                verify_media(pt, generation * 60 + 40)
                previous_pt = pt
                print(json.dumps({"case": "bridge-codec-swap", "generation": generation, "pt": pt,
                                  "ports": ports, "matching_rtp_per_leg": 20, "quota": quota,
                                  "rtcp_both_ways": True, "deferred": deferred, "fault_leg": fault_leg}))
            if deferred:
                transaction = {"call-id": call_id, "from-tag": "caller", "to-tag": "callee", "codec-transaction": 4}
                offer = {**transaction, "command": "offer", "codec-defer": 1, "sdp": sdp(CALLER, 0, 4)}
                assert exchange(offer).get("codec-phase") == "prepared"
                abort = {**transaction, "command": "codec abort"}
                aborted = exchange(abort)
                assert aborted.get("codec-phase") == "aborted" and exchange(abort) == aborted, aborted
                assert exchange(offer).get("result") == "error"
                assert state() == ports
                verify_media(previous_pt, 240)
        finally:
            if call_id in request("list")["calls"]:
                teardown(call_id)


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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--repacketization", action="store_true", help="verify PCMA with symmetric codecs and different ptime")
    modes.add_argument("--dialogue", action="store_true", help="verify media after a rejected dialogue association")
    modes.add_argument("--bridge-codec-swap", action="store_true", help="verify native PCMA-to-PCMU bridge transition")
    modes.add_argument("--deferred-bridge-codec-swap", action="store_true", help="verify deferred G.711 bridge transition")
    parser.add_argument("--bridge-fault-leg", type=int, choices=(1, 2), help="require an injected G.711 bridge failure")
    args = parser.parse_args()
    if args.bridge_fault_leg and not args.deferred_bridge_codec_swap:
        parser.error("--bridge-fault-leg requires --deferred-bridge-codec-swap")
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or subprocess.check_output(["ip", "route", "show", "default"], text=True).strip()):
        parser.exit(1, "Use an isolated loopback-only network namespace\n")
    if args.repacketization:
        check_repacketization()
    elif args.dialogue:
        check_invalid_dialogue()
    elif args.bridge_codec_swap:
        check_bridge_codec_swap()
    elif args.deferred_bridge_codec_swap:
        check_bridge_codec_swap(deferred=True, fault_leg=args.bridge_fault_leg)
    else:
        run()


if __name__ == "__main__":
    main()
