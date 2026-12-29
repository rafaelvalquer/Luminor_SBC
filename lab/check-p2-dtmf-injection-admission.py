"""Verify a normal DTMF injection with direction admission in a private lab."""

import argparse
from contextlib import closing
import re
import select
import socket
import struct
import time

from rtpengine_ng import exchange, request


CALL = "p2-dtmf-injection-admission"
HOST = "127.0.0.1"
CLASSES = ("pcma-to-g729", "pcmu-to-g729", "g729-to-pcma", "g729-to-pcmu")


def signal(command, port, *, event=True):
    answer = command == "answer"
    payloads = "8 101" if event else "8"
    event_lines = ("a=rtpmap:101 telephone-event/8000", "a=fmtp:101 0-15") if event else ()
    sdp = "\r\n".join((
        "v=0", f"o=lab 1 1 IN IP4 {HOST}", "s=dtmf", f"c=IN IP4 {HOST}", "t=0 0",
        f"m=audio {port} RTP/AVP {payloads}", "a=rtpmap:8 PCMA/8000",
        *event_lines, "a=sendrecv", "",
    ))
    fields = {"command": command, "call-id": CALL, "from-tag": "caller",
              "codec-transaction": 1, "codec-final": int(answer), "codec-peak": 1,
              "flags": ["inject DTMF"], "sdp": sdp}
    if answer:
        fields["to-tag"] = "callee"
    return exchange(fields)


def send_audio(source, port, sequence):
    packet = struct.pack("!BBHII", 0x80, 8, sequence, 160 * sequence, 0x12345678)
    source.sendto(packet + b"\xd5" * 160, (HOST, port))


def play(**options):
    return exchange({"command": "play DTMF", "call-id": CALL, "from-tag": "caller",
                     "code": 5, "duration": 120, **options})


def warm_media(source, port):
    for sequence in range(10):
        send_audio(source, port, sequence)
        time.sleep(0.02)


def codec_state():
    reply = exchange({"command": "query", "call-id": CALL, "codec-usage": 1, "codec-reservation": 1})
    assert reply["result"] == "ok", reply
    vectors = reply["codec-usage"], reply["codec-reservation"]
    for vector in vectors:
        assert all(vector[name] == 0 for name in CLASSES), vector
    return vectors


def participants():
    reply = exchange({"command": "query", "call-id": CALL})
    assert reply["result"] == "ok", reply
    return {
        tag: (party.get("label"), [
            (stream["local port"], stream["endpoint"], sorted(stream["flags"]))
            for media in party["medias"] for stream in media["streams"]
        ])
        for tag, party in reply["tags"].items()
    }


def check_event(source, sink, port):
    reply = play()
    assert reply["result"] == "ok", reply
    timestamps = set()
    finals = []
    for sequence in range(10, 90):
        send_audio(source, port, sequence)
        while select.select([sink], [], [], 0.02)[0]:
            data = sink.recv(2048)
            if data[1] & 0x7F != 101:
                continue
            _, _, _, timestamp, _, digit, volume, duration = struct.unpack("!BBHIIBBH", data)
            assert digit == 5, data
            timestamps.add(timestamp)
            if volume & 0x80:
                finals.append(duration)
        if len(finals) >= 3:
            break
    assert len(timestamps) == 1 and finals == [960] * 3, (timestamps, finals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--expect-rejection", action="store_true")
    modes.add_argument("--no-event", action="store_true")
    args = parser.parse_args()
    assert request("list")["calls"] == []
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as source, \
         closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as sink:
        source.bind((HOST, 0))
        sink.bind((HOST, 0))
        offer = signal("offer", source.getsockname()[1], event=not args.no_event)
        if args.expect_rejection:
            assert offer.get("error-reason") == "Codec direction plan unavailable", offer
            assert request("list")["calls"] == []
            print("PASS: original admission rejected the DTMF offer without a residual session")
            return
        try:
            assert offer["result"] == "ok", offer
            answer = signal("answer", sink.getsockname()[1], event=not args.no_event)
            assert answer["result"] == "ok", answer
            for message in (offer, answer):
                peak = message["codec-peak"]
                assert peak["status"] == "prepared" and all(peak[key] == 0 for key in CLASSES), peak
            payloads = "8" if args.no_event else "8 101"
            media = re.search(rf"^m=audio (\d+) RTP/AVP {payloads}\r?$", answer["sdp"], re.M)
            assert media, answer
            before = codec_state()
            parties = participants()
            relabel = play(**{"set-label": "unexpected-dtmf-label"})
            assert relabel.get("error-reason") == (
                "Participant relabeling unavailable with codec direction admission"), relabel
            all_legs = play(all="all")
            assert all_legs.get("error-reason") == (
                "DTMF injection requires one participant with codec direction admission"), all_legs
            early = play()
            assert early.get("error-reason") == "No SSRC context present for DTMF injection", early
            assert participants() == parties
            warm_media(source, int(media[1]))
            if args.no_event:
                parties = participants()
                refused = play()
                assert refused.get("error-reason") == (
                    "Negotiated RFC 4733 payload required with codec direction admission"), refused
                assert participants() == parties
            else:
                check_event(source, sink, int(media[1]))
            assert codec_state() == before
        finally:
            exchange({"command": "delete", "call-id": CALL, "delete delay": 0})
    assert request("list")["calls"] == []
    if args.no_event:
        print("PASS: call without RFC 4733 rejected injection and preserved its zero reservation")
    else:
        print("PASS: admitted DTMF injection preserved digit 5, 120 ms and zero codec-direction demand")


if __name__ == "__main__":
    main()
