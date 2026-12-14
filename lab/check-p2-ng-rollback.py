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

from rtpengine_ng import NG_HOST, NG_PORT, exchange, request


RELAY = "192.168.56.20"
ENDPOINTS = (("192.168.56.40", 24000), ("192.168.56.30", 24100))
TAGS = ("caller", "callee")
PAYLOAD_TYPES = (8, 18)
FRAME_LENGTHS = (160, 20)
FRAMES = 100
WARMUP = 10
STAGES = ("before-apply", "offer-applied", "answer-applied", "answer-rendered",
          "deferred-transcode", "deferred-transcode-fault", "deferred-transcode-active-fault",
          "deferred-transcode-active-first-fault", "deferred-transcode-lost-final")
EXPECTED_USAGE = {"pcma-to-g729": 1, "pcmu-to-g729": 0, "g729-to-pcma": 1, "g729-to-pcmu": 0}


def signal(call, command, generation, *, replacement=False, initial=False, g711="PCMA"):
    side = int(command == "answer")
    address, port = ENDPOINTS[side]
    codec = (g711, "G729")[side]
    pt = (0 if g711 == "PCMU" else 8, 18)[side]
    port = 0 if replacement and not side else port
    direction = "inactive" if replacement and side else "sendrecv"
    lines = [
        "v=0", f"o=lab {side + 1} {generation} IN IP4 {address}",
        "s=NG rollback", f"c=IN IP4 {address}", "t=0 0",
        f"m=audio {port} RTP/AVP {pt}", "a=mid:1",
        f"a=rtpmap:{pt} {codec}/8000", f"a={direction}",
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
        fields["codec"] = {"mask": [g711], "transcode": ["G729"]}
    return fields


def state(call):
    reply = exchange({"command": "query", "call-id": call, "codec-usage": 1, "codec-reservation": 1})
    if reply.get("result") != "ok":
        raise RuntimeError(f"Query failed: {reply}")
    ports = [[stream.get("local port") for stream in reply["tags"][tag]["medias"][0]["streams"]]
             for tag in TAGS]
    return {"ports": ports, "usage": reply["codec-usage"], "reserved": reply["codec-reservation"]}


def transmit(sockets, ports, audio, progress, *, frames=FRAMES, capture=None, offset=0,
             payload_types=PAYLOAD_TYPES):
    received = [[], []]
    unexpected = [0, 0]
    deadline = time.monotonic()
    for index in range(frames + 5):
        sent_at = time.monotonic()
        if index < frames:
            for side, endpoint in enumerate(sockets):
                size = FRAME_LENGTHS[side]
                header = struct.pack("!BBHII", 0x80, payload_types[side],
                                     100 + offset + index, 160 * (offset + index), 0x417000 + side)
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
                        or packet[0] != 0x80 or packet[1] & 0x7F != payload_types[side]):
                    unexpected[side] += 1
                    continue
                received[side].append(struct.unpack_from("!HII", packet, 2))
                if capture:
                    capture[side].write(packet[12:])
        if index in (24, 49, 79):
            progress.put((index, sent_at))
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


def send_without_receiving(fields):
    cookie = secrets.token_hex(12).encode("ascii")
    wire = cookie + b" " + json.dumps(fields, separators=(",", ":")).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
        connection.sendto(wire, (NG_HOST, NG_PORT))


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
                if progress.get(timeout=3)[0] != 24:
                    raise RuntimeError("Did not reach the injection point during media transmission")
                reply = repeated_error(fields)
                after = state(call)
                if progress.get(timeout=3)[0] != 49:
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


def check_transcoded_rtcp(ports):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in TAGS]
        for side, (endpoint, (host, port)) in enumerate(zip(sockets, ENDPOINTS, strict=True)):
            endpoint.bind((host, port + 1))
            endpoint.settimeout(1)
            report = struct.pack("!BBH6I", 0x80, 200, 6, 0x417000 + side, 0xE0080000, 0,
                                 0xFFEEDDAA, 1, 1)
            endpoint.sendto(report, (RELAY, ports[side][1]))
        results = []
        for side, endpoint in enumerate(sockets):
            packet, addr = endpoint.recvfrom(2048)
            assert addr == (RELAY, ports[side][1]), addr
            version, kind, length, ssrc, _, _, timestamp, count, octets = struct.unpack("!BBH6I", packet)
            assert (version, kind, length, ssrc) == (0x80, 200, 6, 0x417000 + 1 - side), packet.hex()
            assert timestamp != 0xFFEEDDAA and count > 1 and octets > count, packet.hex()
            results.append({"ssrc": ssrc, "packets": count, "octets": octets})
    return results


def check_deferred_transcode(audio, stage, audio_out, g711):
    fault = stage.endswith("-fault")
    active_fault = "-active-" in stage
    lost_final = stage == "deferred-transcode-lost-final"
    call = "p2-direction-fault-first" if stage.endswith("-first-fault") else "p2-direction-fault-second"
    if not fault:
        call = "p2-direction-transcode"
    competitor = "p2-direction-quota-competitor"
    capacity_probe = "p2-direction-quota-probe"
    empty = dict.fromkeys(EXPECTED_USAGE, 0)
    forward, reverse = f"{g711.lower()}-to-g729", f"g729-to-{g711.lower()}"
    expected = {**empty, forward: 1, reverse: 1}
    payload_types = (0, 18) if g711 == "PCMU" else PAYLOAD_TYPES
    assert not request("list")["calls"]

    def message(command, generation, direction):
        data = signal(call, command, generation, initial=command == "offer" and generation == 1, g711=g711)
        data["sdp"] = data["sdp"].replace("a=mid:1\r\n", "").replace("a=sendrecv", f"a={direction}")
        data["replace"] = ["origin-full"] if generation == 1 else ["origin"]
        if generation > 1:
            data.pop("codec", None)
            if command == "offer":
                data["codec-defer"] = 1
        return data

    def negotiate(command, generation, direction, phase):
        reply = exchange(message(command, generation, direction))
        assert reply["result"] == "ok" and reply.get("codec-phase") == phase, reply
        return reply

    def clean():
        for call_id in request("list")["calls"]:
            if call_id in (call, competitor, capacity_probe):
                assert exchange({"command": "delete", "call-id": call_id, "delete delay": 0})["result"] == "ok"

    with ExitStack() as stack:
        stack.callback(clean)
        captured = None
        fault_frames = FRAMES
        if audio_out:
            audio_out.mkdir(exist_ok=False)
            law = "mulaw" if g711 == "PCMU" else "alaw"
            captured = [stack.enter_context((audio_out / name).open("wb"))
                        for name in (f"caller.{law}", "callee.g729")]
            fault_frames = 200
        endpoints = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in TAGS]
        for endpoint, address in zip(endpoints, ENDPOINTS, strict=True):
            endpoint.bind(address)
            endpoint.setblocking(False)
        negotiate("offer", 1, "sendrecv", None)
        negotiate("answer", 1, "sendrecv", None)
        active = state(call)
        held = {"ports": active["ports"], "usage": empty, "reserved": empty}
        assert active["usage"] == active["reserved"] == expected, active
        transitions = ((3, "inactive", active, held), (4, "sendrecv", held, active)) if active_fault else (
            (2, "inactive", active, held), (3, "sendrecv", held, active))
        ports = [pair[0] for pair in active["ports"]]
        for generation, direction, before, after in transitions:
            proposal = negotiate("offer", generation, direction, "prepared")
            assert state(call) == before
            if not fault and not lost_final and direction == "sendrecv":
                for command, (_, port) in zip(("offer", "answer"), ENDPOINTS, strict=True):
                    fields = signal(competitor, command, 1, initial=command == "offer", g711=g711)
                    fields["sdp"] = fields["sdp"].replace(f"m=audio {port} ", f"m=audio {port + 20} ")
                    result = exchange(fields)
                    assert result["result"] == "ok", result
                pressure = state(competitor)
                assert pressure["usage"] == pressure["reserved"] == expected, pressure
                denial = exchange(message("answer", generation, direction))
                assert denial.get("error-reason") == "Codec conversion limit reached", denial
                assert state(call) == held and state(competitor) == pressure
                assert exchange(message("offer", generation, direction)) == proposal
                spare = signal(capacity_probe, "answer", 1, g711=g711)
                spare["command"] = "offer"
                spare["codec-final"] = 0
                spare.pop("to-tag")
                spare["codec"] = {"mask": ["G729"], "transcode": [g711]}
                result = exchange(spare)
                assert result["result"] == "ok", result
                probe = exchange({"command": "query", "call-id": capacity_probe, "codec-reservation": 1})
                assert probe["codec-reservation"] == {**empty, forward: 1}, probe
                assert exchange({"command": "delete", "call-id": capacity_probe, "delete delay": 0})["result"] == "ok"
                if g711 == "PCMU":
                    pcma_offer = signal(capacity_probe, "offer", 1, initial=True)
                    assert exchange(pcma_offer)["result"] == "ok"
                    pcma_probe = exchange({"command": "query", "call-id": capacity_probe, "codec-reservation": 1})
                    assert pcma_probe["codec-reservation"] == {**empty, "g729-to-pcma": 1}, pcma_probe
                    assert exchange({"command": "delete", "call-id": capacity_probe, "delete delay": 0})["result"] == "ok"
                assert exchange({"command": "delete", "call-id": competitor, "delete delay": 0})["result"] == "ok"
            if fault and generation == 3:
                def reject_answer():
                    rejected = exchange(message("answer", generation, direction))
                    assert rejected == {"result": "error", "error-reason": "Could not commit media direction"}, rejected
                    assert state(call) == before
                    assert exchange(message("offer", generation, direction)) == proposal

                if active_fault:
                    progress = Queue()
                    with ThreadPoolExecutor(max_workers=1) as executor:
                        stream = executor.submit(transmit, endpoints, ports, audio, progress,
                                                 frames=fault_frames, capture=captured, payload_types=payload_types)
                        assert progress.get(timeout=3)[0] == 24
                        check_transcoded_rtcp(active["ports"])
                        reject_answer()
                        check_transcoded_rtcp(active["ports"])
                        during_fault = stream.result()
                    assert all(item["packets"] == fault_frames and len(item["ssrcs"]) == 1
                               and not item["discontinuities"] and item["unexpected"] == 0
                               for item in during_fault), during_fault
                else:
                    reject_answer()
            if lost_final and direction == "sendrecv":
                send_without_receiving(message("answer", generation, direction))
                deadline = time.monotonic() + 1
                while state(call) != after:
                    assert time.monotonic() < deadline, "Lost NG answer did not commit"
                    time.sleep(.01)
                progress = Queue()
                with ThreadPoolExecutor(max_workers=1) as executor:
                    stream = executor.submit(transmit, endpoints, ports, audio, progress,
                                             payload_types=payload_types)
                    assert progress.get(timeout=3)[0] == 24
                    check_transcoded_rtcp(active["ports"])
                    final = negotiate("answer", generation, direction, "committed")
                    assert final["codec-transaction"] == generation, final
                    stale = exchange(message("answer", generation - 1, "inactive"))
                    assert stale.get("error-reason") == "Codec transaction does not match the pending offer", stale
                    conflicting = exchange(message("answer", generation, "inactive"))
                    assert conflicting.get("error-reason") == "Codec direction request differs from its receipt", conflicting
                    rejected_at = time.monotonic()
                    assert state(call) == after
                    check_transcoded_rtcp(active["ports"])
                    assert progress.get(timeout=3)[0] == 49
                    index, sent_at = progress.get(timeout=3)
                    assert index == 79 and sent_at > rejected_at, "RTP did not overlap NG replay and rejection"
                    during_replay = stream.result()
                assert all(item["packets"] == FRAMES and len(item["ssrcs"]) == 1
                           and not item["discontinuities"] and item["unexpected"] == 0
                           for item in during_replay), during_replay
            else:
                final = negotiate("answer", generation, direction, "committed")
            assert exchange(message("answer", generation, direction)) == final
            assert state(call) == after
        if g711 == "PCMU":
            for generation, offer_direction, answer_direction, quota in (
                    (5, "sendonly", "recvonly", {**empty, forward: 1}),
                    (6, "recvonly", "sendonly", {**empty, reverse: 1}),
                    (7, "sendrecv", "sendrecv", expected)):
                negotiate("offer", generation, offer_direction, "prepared")
                negotiate("answer", generation, answer_direction, "committed")
                assert state(call) == {"ports": active["ports"], "usage": quota, "reserved": quota}
        offset = fault_frames if active_fault else FRAMES if lost_final else 0
        media = transmit(endpoints, ports, audio, Queue(), offset=offset,
                         payload_types=payload_types)
        assert all(item["packets"] == FRAMES and len(item["ssrcs"]) == 1
                   and not item["discontinuities"] and item["unexpected"] == 0 for item in media), media
        rtcp = check_transcoded_rtcp(active["ports"])
    assert not request("list")["calls"]
    print(json.dumps({"case": stage, "g711": g711, "rtp": media, "rtcp": rtcp,
                      "rtp_during_fault": during_fault if active_fault else None,
                      "quota_before": active["reserved"], "quota_during_hold": held["reserved"],
                      "competing_quota_rejected": not fault and not lost_final,
                      "rtp_during_replay": during_replay if lost_final else None,
                      "rollback_preserved_pending": fault, "remaining": 0}))
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("g711", type=Path, help="raw 8 kHz G.711 test tone (A-law by default)")
    parser.add_argument("--pcmu", action="store_true", help="use a μ-law tone in the deferred transcode scenarios")
    parser.add_argument("g729", type=Path, help="raw G.729 test tone, 20 bytes per RTP packet")
    parser.add_argument("--audio-out", type=Path, help="save four seconds of media received across an active fault")
    args = parser.parse_args()
    if (os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino
            or len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) != 1
            or any(subprocess.check_output(["ip", family, "route", "show", "default"], text=True).strip()
                   for family in ("-4", "-6"))):
        parser.error("Use an isolated loopback-only network namespace")
    if args.pcmu and not args.stage.startswith("deferred-transcode"):
        parser.error("--pcmu requires a deferred-transcode scenario")
    audio = [args.g711.read_bytes(), args.g729.read_bytes()]
    if args.audio_out and args.stage != "deferred-transcode-active-fault":
        parser.error("--audio-out requires deferred-transcode-active-fault")
    frames = 200 if args.audio_out else FRAMES
    if any(len(samples) < frames * size for samples, size in zip(audio, FRAME_LENGTHS, strict=True)):
        parser.error(f"Supply at least {frames} audio frames for each endpoint")
    if args.stage.startswith("deferred-transcode"):
        return 0 if check_deferred_transcode(audio, args.stage, args.audio_out, "PCMU" if args.pcmu else "PCMA") else 1
    return 0 if check(args.stage, audio) else 1


if __name__ == "__main__":
    raise SystemExit(main())
