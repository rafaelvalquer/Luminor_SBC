"""Check isolated NG reoffers with an established one-section RTP/AVP call."""

import argparse
from contextlib import ExitStack
import json
import os
import select
import socket
import struct
import subprocess
import time

from rtpengine_ng import exchange, request


CALL_ID = "p2-prepared-offer-sdp"
TWO_SECTION_CALL = "p2-prepared-two-sections"
ADDRESSES = ("192.168.56.40", "192.168.56.30")
PORTS = (24000, 24100)
TAGS = ("caller", "callee")
RELAY = "192.168.56.20"
FAILURE = "Error rewriting SDP"


def signal(command, generation, side, *, payload=8, ptime=20, direction="sendrecv",
           attribute=None, expected=None, inject=False, first=False, passthrough=False, port=None):
    address = ADDRESSES[side]
    codec = {0: "PCMU", 8: "PCMA"}[payload]
    lines = [
        "v=0", f"o=lab 17 {4 + generation} IN IP4 {address}",
        "s=confirmed" if first else "s=new source session name",
        f"c=IN IP4 {address}", "t=0 0", f"m=audio {PORTS[side] if port is None else port} RTP/AVP {payload}",
        f"a=rtpmap:{payload} {codec}/8000", f"a={direction}", f"a=ptime:{ptime}",
    ]
    if attribute:
        lines.append(attribute)
    if passthrough:
        lines.insert(5, "a=sendrecv")
    origin = side if command == "offer" else 1 - side
    fields = {
        "command": command, "call-id": CALL_ID, "from-tag": TAGS[origin],
        "codec-transaction": generation, "codec-final": int(command == "answer"),
        "replace": ["origin-full", "session-name"], "sdp": "\r\n".join([*lines, ""]),
    }
    if not first:
        fields["to-tag"] = TAGS[1 - origin]
    if inject:
        fields["test-reject-prepared-sdp"] = 1
    if passthrough:
        fields["flags"] = ["passthrough"]
    reply = exchange(fields)
    if expected:
        assert reply.get("error-reason") == expected, reply
        assert "sdp" not in reply and "codec-transaction" not in reply, reply
        return []
    assert reply.get("result") == "ok" and reply["codec-transaction"] == generation, reply
    return reply["sdp"].splitlines()


def query():
    state = exchange({"command": "query", "call-id": CALL_ID, "codec-usage": 1, "codec-reservation": 1})
    ports = [[stream["local port"] for stream in state["tags"][tag]["medias"][0]["streams"]]
             for tag in TAGS]
    assert all(len(pair) == 2 and pair[0] != pair[1] for pair in ports), ports
    return ports, state.get("codec-usage"), state.get("codec-reservation")


def relay_rtp(endpoints, ports, first):
    sent = set(range(first, first + 10))
    for sequence in sorted(sent):
        for index, endpoint in enumerate(endpoints):
            packet = struct.pack("!BBHII", 0x80, 8, sequence, sequence * 160, 0x49210000 + index)
            endpoint.sendto(packet + bytes([0xD5]) * 160, (RELAY, ports[index][0]))
        time.sleep(0.02)
    received = [set(), set()]
    deadline = time.monotonic() + 2
    while received != [sent, sent] and time.monotonic() < deadline:
        readable, _, _ = select.select(endpoints, (), (), max(0, deadline - time.monotonic()))
        for endpoint in readable:
            index = endpoints.index(endpoint)
            packet, source = endpoint.recvfrom(2048)
            assert source == (RELAY, ports[index][0]) and packet[1] & 0x7F == 8, (source, packet[:12])
            sequence, timestamp, ssrc = struct.unpack_from("!HII", packet, 2)
            assert sequence in sent and sequence not in received[index], (index, sequence)
            assert timestamp == sequence * 160 and ssrc == 0x49210000 + (1 - index), (index, packet[:12].hex())
            received[index].add(sequence)
    assert received == [sent, sent], received
    return [len(sequences) for sequences in received]


def verify_namespace():
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        raise SystemExit("Use an isolated loopback-only network namespace")


def check(inject, advertised_address):
    verify_namespace()
    assert request("list")["calls"] == []
    initial = signal("offer", 1, 0, first=True)
    signal("answer", 1, 1)
    state = query()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as callee:
        endpoints = [caller, callee]
        for endpoint, address, port in zip(endpoints, ADDRESSES, PORTS, strict=True):
            endpoint.bind((address, port))
        before = relay_rtp(endpoints, state[0], 100)
        after = None
        if inject:
            signal("offer", 2, 0, payload=0, ptime=30, direction="sendonly", expected=FAILURE, inject=True)
            assert query() == state
            after = relay_rtp(endpoints, state[0], 110)

        changed = signal("offer", 2, 0, payload=0, ptime=30, direction="sendonly")
        assert changed[1].split()[2] == str(int(initial[1].split()[2]) + 1), (initial, changed)
        assert changed[2] == initial[2] and "a=sendonly" in changed and "a=ptime:30" in changed, changed
        assert f"c=IN IP4 {advertised_address}" in changed, changed
        assert any(line.endswith("RTP/AVP 0") for line in changed if line.startswith("m=audio ")), changed
        assert query()[0] == state[0]
        signal("answer", 2, 1, payload=0, ptime=30, direction="recvonly")

        extension = "a=extmap:1 urn:ietf:params:rtp-hdrext:ssrc-audio-level"
        reverse = signal("offer", 3, 1, payload=8, ptime=20)
        assert "a=sendrecv" in reverse and "a=ptime:20" in reverse, reverse
        signal("answer", 3, 0)
        added = signal("offer", 4, 1, attribute=extension)
        assert extension in added, added
        signal("answer", 4, 0)
        removed = signal("offer", 5, 1)
        assert extension not in removed, removed
        signal("answer", 5, 0)
        original_ports = query()[0]
        signal("offer", 6, 1, port=PORTS[1] + 2)
        changed_ports = query()[0]
        assert changed_ports[0] != original_ports[0] and changed_ports[1] == original_ports[1], changed_ports
        signal("answer", 6, 0)
        passthrough = signal("offer", 7, 1, passthrough=True, port=PORTS[1] + 2)
        media_line = next(index for index, line in enumerate(passthrough) if line.startswith("m="))
        assert "a=sendrecv" in passthrough[:media_line], passthrough
        signal("answer", 7, 0)
    assert request("list")["calls"] == [CALL_ID]
    reply = exchange({"command": "delete", "call-id": CALL_ID, "delete delay": 0})
    assert reply.get("result") == "ok" and request("list")["calls"] == [], reply
    print(json.dumps({"rtp_before": before, "rtp_after_refusal": after, "ports": state[0],
                      "versions": [initial[1].split()[2], changed[1].split()[2]],
                      "reverse_reoffer": True, "extmap_add_remove": True, "port_change": True, "passthrough": True,
                      "advertised_address": advertised_address, "calls_remaining": 0}))


def two_section_signal(command, generation, offerer, *, reject_first=False, inject=False, omit_mid=False):
    side = offerer ^ (command == "answer")
    address, port = ADDRESSES[side], PORTS[side]
    first_line = "m=audio 0 RTP/AVP 0" if reject_first else f"m=audio {port} RTP/AVP 8"
    lines = [
        "v=0", f"o=lab {17 + side} {generation} IN IP4 {address}",
        "s=reject prepared SDP" if inject else "s=two sections",
        f"c=IN IP4 {address}", "t=0 0", first_line, f"c=IN IP4 {address}",
        "a=rtpmap:0 PCMU/8000" if reject_first else "a=rtpmap:8 PCMA/8000",
        "a=ptime:30", f"m=audio {port + 2} RTP/AVP 8", "a=mid:second",
        "a=rtpmap:8 PCMA/8000", "a=ptime:20",
    ]
    if not omit_mid:
        lines.insert(7, "a=mid:first")
    fields = {"command": command, "call-id": TWO_SECTION_CALL, "from-tag": TAGS[offerer],
              "codec-transaction": generation, "codec-final": int(command == "answer"),
              "replace": ["origin-full", "session-name"], "sdp": "\r\n".join([*lines, ""])}
    if generation > 1 or command == "answer":
        fields["to-tag"] = TAGS[1 - offerer]
    return exchange(fields)


def two_section_state():
    reply = exchange({"command": "query", "call-id": TWO_SECTION_CALL,
                      "codec-usage": 1, "codec-reservation": 1})
    assert reply.get("result") == "ok", reply
    ports = [[[stream.get("local port") for stream in media["streams"]]
              for media in reply["tags"][tag]["medias"]] for tag in TAGS]
    return ports, reply["codec-usage"], reply["codec-reservation"]


def relay_rtcp(endpoints, ports, marker):
    reports = [struct.pack("!BBHI", 0x80, 201, 1, marker + side) for side in range(2)]
    for side, endpoint in enumerate(endpoints):
        endpoint.sendto(reports[side], (RELAY, ports[side][1]))
    for side, endpoint in enumerate(endpoints):
        packet, source = endpoint.recvfrom(2048)
        assert source == (RELAY, ports[side][1]) and packet == reports[1 - side], (source, packet.hex())


def check_two_sections(inject, advertised_address):
    verify_namespace()
    assert request("list")["calls"] == []
    for offerer in (0, 1):
        with ExitStack() as stack:
            sockets = []
            for index in range(4):
                pair = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in TAGS]
                for side, endpoint in enumerate(pair):
                    endpoint.bind((ADDRESSES[side], PORTS[side] + index))
                    endpoint.settimeout(1)
                sockets.append(pair)
            try:
                for command in ("offer", "answer"):
                    reply = two_section_signal(command, 1, offerer)
                    assert reply.get("result") == "ok", reply
                before = two_section_state()
                for i in range(2):
                    ports = [leg[i] for leg in before[0]]
                    relay_rtp(sockets[2 * i], ports, 100)
                    relay_rtcp(sockets[2 * i + 1], ports, 0x481000 + 4 * i)
                if inject:
                    for _ in range(2):
                        failure = two_section_signal("offer", 2, offerer, reject_first=True, inject=True)
                        assert failure == {"result": "error", "error-reason": FAILURE}, failure
                    after = two_section_state()
                    assert before == after, {"before": before, "after": after}
                    for i in range(2):
                        ports = [leg[i] for leg in after[0]]
                        relay_rtp(sockets[2 * i], ports, 110)
                        relay_rtcp(sockets[2 * i + 1], ports, 0x481010 + 4 * i)
                offer = two_section_signal("offer", 2, offerer, reject_first=True)
                assert offer.get("result") == "ok" and offer["codec-transaction"] == 2, offer
                lines = offer["sdp"].splitlines()
                media = [line for line in lines if line.startswith("m=audio ")]
                assert media == ["m=audio 0 RTP/AVP 0",
                                 f"m=audio {before[0][1 - offerer][1][0]} RTP/AVP 8"], offer
                assert "a=mid:first" in lines and "a=mid:second" in lines, offer
                assert lines.count(f"c=IN IP4 {advertised_address}") == 2, offer
                answer = two_section_signal("answer", 2, offerer, reject_first=True)
                assert answer.get("result") == "ok" and answer["codec-final"] == 1, answer
                active = two_section_state()
                assert [leg[1] for leg in active[0]] == [leg[1] for leg in before[0]], active
                relay_rtp(sockets[2], [leg[1] for leg in active[0]], 120)
                fallback = two_section_signal("offer", 3, offerer, reject_first=True, omit_mid=True)
                assert fallback.get("result") == "ok" and "a=mid:first\r\n" in fallback["sdp"], fallback
                answer = two_section_signal("answer", 3, offerer, reject_first=True)
                assert answer.get("result") == "ok" and answer["codec-final"] == 1, answer
            finally:
                if TWO_SECTION_CALL in request("list")["calls"]:
                    reply = exchange({"command": "delete", "call-id": TWO_SECTION_CALL, "delete delay": 0})
                    assert reply.get("result") == "ok", reply
            assert request("list")["calls"] == []
        print(json.dumps({"offerer": TAGS[offerer], "sections": 2, "fault": inject,
                          "before": before, "rtp_rtcp_after_refusal": True if inject else None,
                          "omitted_mid_preserved": True, "calls_remaining": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inject", action="store_true", help="require a lab build with render failure injection")
    parser.add_argument("--two-sections", action="store_true", help="exercise a rejected and an active audio section")
    parser.add_argument("--advertised-address", default=RELAY)
    options = parser.parse_args()
    check_scenario = check_two_sections if options.two_sections else check
    check_scenario(options.inject, options.advertised_address)
