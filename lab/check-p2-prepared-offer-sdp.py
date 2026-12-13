"""Check isolated NG reoffers with an established one-section RTP/AVP call."""

import argparse
import json
import os
import select
import socket
import struct
import subprocess
import time

from rtpengine_ng import exchange, request


CALL_ID = "p2-prepared-offer-sdp"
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
            sequence = struct.unpack_from("!H", packet, 2)[0]
            assert sequence in sent and sequence not in received[index], (index, sequence)
            received[index].add(sequence)
    assert received == [sent, sent], received
    return [len(sequences) for sequences in received]


def check(inject, advertised_address):
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        raise SystemExit("Use an isolated loopback-only network namespace")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inject", action="store_true", help="require a lab build with render failure injection")
    parser.add_argument("--advertised-address", default=RELAY)
    options = parser.parse_args()
    check(options.inject, options.advertised_address)
