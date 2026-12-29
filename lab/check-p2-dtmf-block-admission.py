"""Exercise synchronous DTMF blocking with codec admission and live RTP."""

import argparse
import re
import select
import socket
import struct
import time

from rtpengine_ng import exchange, request


HOST = "127.0.0.1"
CALL = "p2-dtmf-block"
CLASSES = ("pcma-to-g729", "pcmu-to-g729", "g729-to-pcma", "g729-to-pcmu")
BLOCK_MODE = {"DTMF-security": "silence", "delay-buffer": 40}


def command(name, **fields):
    reply = exchange({"command": name, "call-id": CALL, "from-tag": "caller", **fields})
    assert reply["result"] == "ok", reply
    return reply


def signal(port, generation, direction, *, answer=False, block=False):
    sdp = "\r\n".join((
        "v=0", f"o=lab 1 {generation} IN IP4 {HOST}", "s=dtmf", f"c=IN IP4 {HOST}", "t=0 0",
        f"m=audio {port} RTP/AVP 8 101", "a=rtpmap:8 PCMA/8000",
        "a=rtpmap:101 telephone-event/8000", "a=fmtp:101 0-15", f"a={direction}", "",
    ))
    fields = {"codec-transaction": generation, "codec-final": int(answer), "codec-peak": 1, "sdp": sdp}
    if generation > 1 or answer:
        fields["to-tag"] = "callee"
    if block:
        fields.update(BLOCK_MODE, flags=["block-DTMF"])
    reply = command("answer" if answer else "offer", **fields)
    assert all(reply["codec-peak"][name] == 0 for name in CLASSES), reply
    return reply


def assert_empty_reservation():
    reply = command("query", **{"codec-usage": 1, "codec-reservation": 1})
    for key in ("codec-usage", "codec-reservation"):
        assert all(reply[key][name] == 0 for name in CLASSES), reply[key]


def audio_and_event(source, sink, port, seq, *, blocked):
    audio = 0
    events = []
    destination = HOST, port
    for offset in range(32):
        sequence = seq + offset
        timestamp = sequence * 160
        payload = b"\xd5" * 160
        pt = 8
        if 8 <= offset < 15:
            pt = 101 | (0x80 if offset == 8 else 0)
            timestamp = (seq + 8) * 160
            duration = 160 * min(offset - 7, 5)
            payload = struct.pack("!BBH", 5, 10 | (0x80 if offset >= 12 else 0), duration)
        packet = struct.pack("!BBHII", 0x80, pt, sequence, timestamp, 0x12345678)
        source.sendto(packet + payload, destination)
        deadline = time.monotonic() + 0.02
        while (remaining := deadline - time.monotonic()) > 0 and select.select([sink], [], [], remaining)[0]:
            data = sink.recv(2048)
            if data[1] & 0x7f == 8:
                audio += 1
            elif data[1] & 0x7f == 101:
                events.append(data[12:])
    assert audio >= 10, (blocked, audio, events)
    if blocked:
        assert not events, events
    else:
        assert len(events) == 7 and all(event[0] == 5 for event in events), events


def transcode(call, *, answer=False):
    payload, encoding = (18, "G729") if answer else (8, "PCMA")
    sdp = "\r\n".join((
        "v=0", f"o=lab 2 1 IN IP4 {HOST}", "s=quota", f"c=IN IP4 {HOST}", "t=0 0",
        f"m=audio {23102 if answer else 23100} RTP/AVP {payload}",
        f"a=rtpmap:{payload} {encoding}/8000", "a=sendrecv", "",
    ))
    fields = {"command": "answer" if answer else "offer", "call-id": call,
              "from-tag": "caller", "codec-transaction": 1, "sdp": sdp,
              "codec-final": int(answer), "supports": ["load limit"]}
    if answer:
        fields["to-tag"] = "callee"
    else:
        fields["codec"] = {"mask": ["PCMA"], "transcode": ["G729"]}
    return exchange(fields)


def g729_state(call):
    result = exchange({"command": "query", "call-id": call, "codec-usage": 1, "codec-reservation": 1})
    assert result["result"] == "ok", result
    assert all(result[key]["g729-to-pcma"] == 1 for key in ("codec-usage", "codec-reservation")), result
    return (result["codec-usage"], result["codec-reservation"],
            {tag: [(stream.get("local port"), stream["endpoint"], stream["flags"])
                   for media in leg["medias"] for stream in media["streams"]]
             for tag, leg in result["tags"].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--occupied", action="store_true",
                        help="occupy the single G.729 to PCMA conversion slot during the DTMF call")
    args = parser.parse_args()
    assert request("list")["calls"] == []
    parked, competing = "p2-g729-active", "p2-g729-competing"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as source, \
         socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
        source.bind((HOST, 0))
        sink.bind((HOST, 0))
        try:
            if args.occupied:
                assert transcode(parked)["result"] == "ok"
                assert transcode(parked, answer=True)["result"] == "ok"
                before = g729_state(parked)
                assert transcode(competing) == {"result": "load limit", "message": "Codec conversion limit reached"}
                assert request("list")["calls"] == [parked]
            signal(source.getsockname()[1], 1, "sendrecv", block=True)
            command("block DTMF", flags=["directional"], **BLOCK_MODE)
            answer = signal(sink.getsockname()[1], 1, "sendrecv", answer=True)
            media = re.search(r"^m=audio (\d+) RTP/AVP 8 101\r?$", answer["sdp"], re.M)
            assert media, answer
            port = int(media[1])
            audio_and_event(source, sink, port, 0, blocked=True)
            command("unblock DTMF", flags=["directional"], **{"delay-buffer": 0})
            audio_and_event(source, sink, port, 40, blocked=False)
            command("block DTMF", flags=["directional"])
            audio_and_event(source, sink, port, 80, blocked=True)
            command("unblock DTMF", flags=["directional"])
            audio_and_event(source, sink, port, 120, blocked=False)
            signal(source.getsockname()[1], 2, "inactive", block=True)
            signal(sink.getsockname()[1], 2, "inactive", answer=True)
            signal(source.getsockname()[1], 3, "sendrecv", block=True)
            answer = signal(sink.getsockname()[1], 3, "sendrecv", answer=True)
            media = re.search(r"^m=audio (\d+) RTP/AVP 8 101\r?$", answer["sdp"], re.M)
            assert media, answer
            audio_and_event(source, sink, int(media[1]), 160, blocked=True)
            assert_empty_reservation()
            if args.occupied:
                assert g729_state(parked) == before
                assert exchange({"command": "delete", "call-id": parked, "delete delay": 0})["result"] == "ok"
                assert transcode(competing)["result"] == "ok"
                assert transcode(competing, answer=True)["result"] == "ok"
                g729_state(competing)
                print("PASS: DTMF preserved the occupied G.729 direction and readmission followed teardown")
        finally:
            for call_id in set(request("list")["calls"]) & {CALL, parked, competing}:
                exchange({"command": "delete", "call-id": call_id, "delete delay": 0})
    assert request("list")["calls"] == []
    print("PASS: embedded and directional DTMF block, unblock and SDP resume preserved audio and zero quota")


if __name__ == "__main__":
    main()
