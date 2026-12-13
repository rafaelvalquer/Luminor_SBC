"""Require continuous transcoded RTP and stable ports across an injected NG error."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Queue
import secrets
import socket
import struct
import subprocess
import time

from rtpengine_ng import exchange, request


RELAY = "192.168.56.20"
ENDPOINTS = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
TAGS = ("caller", "callee")
PAYLOAD_TYPES = (8, 18)
FRAME_LENGTHS = (160, 20)
FRAMES = 100
WARMUP = 10
STAGES = ("before-apply", "offer-applied", "answer-applied", "answer-rendered")
EXPECTED_USAGE = {"pcma-to-g729": 1, "pcmu-to-g729": 0, "g729-to-pcma": 1, "g729-to-pcmu": 0}


def signal(call, command, generation, *, replacement=False, initial=False):
    side = int(command == "answer")
    address, port = ENDPOINTS[side]
    codec = ("PCMA", "G729")[side]
    port = 0 if replacement and not side else port
    direction = "inactive" if replacement and side else "sendrecv"
    lines = [
        "v=0", f"o=lab {side + 1} {generation} IN IP4 {address}",
        "s=NG rollback", f"c=IN IP4 {address}", "t=0 0",
        f"m=audio {port} RTP/AVP {PAYLOAD_TYPES[side]}", "a=mid:1",
        f"a=rtpmap:{PAYLOAD_TYPES[side]} {codec}/8000", f"a={direction}",
    ]
    if side:
        lines.append("a=fmtp:18 annexb=no")
    if replacement and not side:
        lines += [f"m=audio {ENDPOINTS[side][1] + 2} RTP/AVP 8",
                  "a=mid:2", "a=rtpmap:8 PCMA/8000", "a=sendrecv"]
    fields = {
        "command": command, "call-id": call, "from-tag": TAGS[0],
        "codec-transaction": generation, "codec-final": side,
        "sdp": "\r\n".join([*lines, ""]),
    }
    if not initial:
        fields["to-tag"] = TAGS[1]
    if not side:
        fields["codec"] = {"mask": ["PCMA"], "transcode": ["G729"]}
    return fields


def state(call):
    reply = exchange({"command": "query", "call-id": call, "codec-usage": 1, "codec-reservation": 1})
    if reply.get("result") != "ok":
        raise RuntimeError(f"Query failed: {reply}")
    ports = [[stream.get("local port") for stream in reply["tags"][tag]["medias"][0]["streams"]]
             for tag in TAGS]
    return {"ports": ports, "usage": reply["codec-usage"], "reserved": reply["codec-reservation"]}


def transmit(sockets, ports, audio, progress):
    received = [[], []]
    unexpected = [0, 0]
    deadline = time.monotonic()
    for index in range(FRAMES + 5):
        if index < FRAMES:
            for side, endpoint in enumerate(sockets):
                size = FRAME_LENGTHS[side]
                header = struct.pack("!BBHII", 0x80, PAYLOAD_TYPES[side],
                                     100 + index, 160 * index, 0x417000 + side)
                endpoint.sendto(header + audio[side][size * index:size * (index + 1)], (RELAY, ports[side]))
        deadline += .02
        time.sleep(max(0, deadline - time.monotonic()))
        for side, endpoint in enumerate(sockets):
            while True:
                try:
                    packet, source = endpoint.recvfrom(2048)
                except BlockingIOError:
                    break
                if (source != (RELAY, ports[side]) or len(packet) != 12 + FRAME_LENGTHS[side]
                        or packet[0] != 0x80 or packet[1] & 0x7F != PAYLOAD_TYPES[side]):
                    unexpected[side] += 1
                    continue
                received[side].append(struct.unpack_from("!HII", packet, 2))
        if index in (24, 49):
            progress.put(index)
    return [continuity(headers, invalid) for headers, invalid in zip(received, unexpected, strict=True)]


def repeated_error(fields):
    cookie = secrets.token_hex(12).encode("ascii")
    wire = cookie + b" " + json.dumps(fields, separators=(",", ":")).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.settimeout(1)
        connection.connect(("127.0.0.1", 2223))
        connection.send(wire)
        original = connection.recv(65535)
        connection.send(wire)
        duplicate = connection.recv(65535)
    prefix, separator, payload = duplicate.partition(b" ")
    if not separator or prefix != cookie or original != duplicate:
        raise RuntimeError("NG did not replay the same error for the same cookie")
    reply = json.loads(payload)
    if reply != {"result": "error", "error-reason": "Error rewriting SDP"}:
        raise RuntimeError(f"Expected the injected error, got {reply}")
    return reply


def continuity(headers, unexpected):
    discontinuities = [
        index for index, ((seq_a, ts_a, _), (seq_b, ts_b, _)) in enumerate(zip(headers, headers[1:]), 1)
        if ((seq_b - seq_a) % 65536, (ts_b - ts_a) % (1 << 32)) != (1, 160)
    ]
    return {
        "packets": len(headers),
        "unexpected": unexpected,
        "ssrcs": sorted({ssrc for _, _, ssrc in headers}),
        "startup_discontinuities": [index for index in discontinuities if index < WARMUP],
        "discontinuities": [index for index in discontinuities if index >= WARMUP],
    }


def check(stage, audio):
    call = f"p2-rollback-{stage}"
    if request("list")["calls"]:
        raise RuntimeError("The rollback test requires an empty daemon")
    with ExitStack() as stack:
        endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in TAGS]
        for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
            endpoint.bind(address)
            endpoint.setblocking(False)
        try:
            for command in ("offer", "answer"):
                reply = exchange(signal(call, command, 1, initial=command == "offer"))
                if reply.get("result") != "ok":
                    raise RuntimeError(f"Could not establish call: {reply}")
            baseline = state(call)
            if (baseline["usage"] != EXPECTED_USAGE or baseline["reserved"] != EXPECTED_USAGE
                    or any(len(pair) != 2 or any(port is None for port in pair) for pair in baseline["ports"])):
                raise RuntimeError(f"Established call has an unexpected quota or invalid ports: {baseline}")
            command = "answer" if stage.startswith("answer") else "offer"
            fields = signal(call, command, 2, replacement=True)
            if command == "answer":
                offer = exchange(signal(call, "offer", 2))
                if offer.get("result") != "ok":
                    raise RuntimeError(f"Could not prepare final answer: {offer}")
                if state(call) != baseline:
                    raise RuntimeError("Final-answer fixture changed ports or quota before the injected error")
            progress = Queue()
            with ThreadPoolExecutor(max_workers=1) as executor:
                stream = executor.submit(transmit, endpoints, [pair[0] for pair in baseline["ports"]], audio, progress)
                if progress.get(timeout=3) != 24:
                    raise RuntimeError("Did not reach the injection point during media transmission")
                reply = repeated_error(fields)
                after = state(call)
                if progress.get(timeout=3) != 49:
                    raise RuntimeError("Did not reach the retry point during media transmission")
                retry = exchange(fields)
                after_retry = state(call)
                media = stream.result()
        finally:
            if call in request("list")["calls"]:
                deleted = exchange({"command": "delete", "call-id": call, "delete delay": 0})
                if deleted.get("result") != "ok":
                    raise RuntimeError(f"Could not delete test call: {deleted}")
    remaining = request("list")["calls"]
    passed = (baseline == after == after_retry and retry == reply and not remaining
              and all(item["packets"] == FRAMES and len(item["ssrcs"]) == 1
                      and not item["discontinuities"] and item["unexpected"] == 0 for item in media))
    print(json.dumps({"stage": stage, "result": "PASS" if passed else "FAIL", "baseline": baseline,
                      "after_error": after, "after_retry": after_retry, "fresh_cookie": retry,
                      "rtp": media, "residual_calls": remaining}))
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("pcma", type=Path, help="raw 8 kHz A-law test tone")
    parser.add_argument("g729", type=Path, help="raw G.729 test tone, 20 bytes per RTP packet")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        parser.error("Use an isolated loopback-only network namespace")
    audio = [args.pcma.read_bytes(), args.g729.read_bytes()]
    if any(len(samples) < FRAMES * size for samples, size in zip(audio, FRAME_LENGTHS, strict=True)):
        parser.error("Supply at least two seconds of test audio for each endpoint")
    return 0 if check(args.stage, audio) else 1


if __name__ == "__main__":
    raise SystemExit(main())
