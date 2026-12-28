"""Verify fixed PCMA/Opus negotiation and media against an isolated NG listener."""

import argparse
from contextlib import ExitStack
import ctypes
import json
import math
import socket
import struct
import time
from uuid import uuid4

from rtpengine_ng import exchange


HOSTS = ("127.0.0.2", "127.0.0.3")
PORTS = (30020, 30040)
TAGS = ("a", "b")
ZERO = {"pcma-to-g729": 0, "pcmu-to-g729": 0, "g729-to-pcma": 0, "g729-to-pcmu": 0}
OPUS = "opus/48000/2"
PCMA = "PCMA/8000"


def sdp(side, pt, encoding, version, mixed=False):
    host = HOSTS[side]
    lines = ["v=0", f"o=- 1 {version} IN IP4 {host}", "s=-", f"c=IN IP4 {host}", "t=0 0",
             f"m=audio {PORTS[side]} RTP/AVP {pt}" + (" 0" if mixed else ""),
             f"a=rtpmap:{pt} {encoding}"]
    if mixed:
        lines.append("a=rtpmap:0 PCMU/8000")
    return "\r\n".join([*lines, "a=sendrecv", ""])


def advertised(reply, encoding, phase=None):
    assert reply["result"] == "ok", reply
    if phase:
        assert reply["codec-phase"] == phase, reply
    medias = [line.split() for line in reply["sdp"].splitlines() if line.startswith("m=")]
    assert len(medias) == 1 and len(medias[0]) == 4 and medias[0][0] == "m=audio", reply
    pt = int(medias[0][3])
    assert (pt == 8 if encoding == PCMA else 96 <= pt <= 127), reply
    maps = [line.lower() for line in reply["sdp"].splitlines() if line.startswith("a=rtpmap:")]
    assert maps == [f"a=rtpmap:{pt} {encoding}".lower()], reply
    return pt, int(medias[0][1])


def alaw_linear(value):
    value ^= 0x55
    exponent = (value >> 4) & 7
    magnitude = ((value & 15) << 4) + 8
    if exponent:
        magnitude = (magnitude + 256) << (exponent - 1)
    return magnitude if value & 128 else -magnitude


ALAW = tuple(map(alaw_linear, range(256)))
FREQUENCIES = (450, 850)


class Audio:
    def __init__(self, stack, enc, pt, relay, *, rtp_sockets=None, rtcp_sockets=None, relay_address="127.0.0.1"):
        self.enc, self.pt, self.relay = enc, pt, relay
        self.relay_address = relay_address
        self.offset = 0
        self.last_header = [None, None]

        def endpoints(supplied, port_offset, timeout):
            if supplied is None:
                supplied = []
                for host, port in zip(HOSTS, PORTS, strict=True):
                    endpoint = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                    endpoint.bind((host, port + port_offset))
                    supplied.append(endpoint)
            if len(supplied) != 2:
                raise ValueError("expected two media endpoints")
            for endpoint in supplied:
                stack.callback(endpoint.settimeout, endpoint.gettimeout())
                endpoint.settimeout(timeout)
            return supplied

        self.sockets = endpoints(rtp_sockets, 0, 0)
        self.rtcp = endpoints(rtcp_sockets, 1, 1)
        opus = ctypes.CDLL("libopus.so.0")
        self.lib = opus
        ptr, integer = ctypes.c_void_p, ctypes.c_int
        errptr = ctypes.POINTER(integer)
        samples = ctypes.POINTER(ctypes.c_int16)
        opus.opus_encoder_create.argtypes = (integer, integer, integer, errptr)
        opus.opus_decoder_create.argtypes = (integer, integer, errptr)
        opus.opus_encoder_create.restype = opus.opus_decoder_create.restype = ptr
        opus.opus_encoder_destroy.argtypes = opus.opus_decoder_destroy.argtypes = (ptr,)
        opus.opus_encode.argtypes = (ptr, samples, integer, ptr, integer)
        opus.opus_decode.argtypes = (ptr, ptr, integer, samples, integer, integer)
        error = integer()
        self.encoder = opus.opus_encoder_create(48000, 2, 2049, ctypes.byref(error))
        assert self.encoder and error.value == 0
        stack.callback(opus.opus_encoder_destroy, self.encoder)
        self.decoder = opus.opus_decoder_create(48000, 2, ctypes.byref(error))
        assert self.decoder and error.value == 0
        stack.callback(opus.opus_decoder_destroy, self.decoder)
        self.tones = []
        for side, encoding in enumerate(enc):
            rate = 48000 if encoding == OPUS else 8000
            wave = [round(9000 * math.sin(2 * math.pi * FREQUENCIES[side] * i / rate))
                    for i in range(rate // 50)]
            if encoding == OPUS:
                self.tones.append((ctypes.c_int16 * 1920)(*(value for sample in wave for value in (sample, sample))))
            else:
                self.tones.append(bytes(min(range(256), key=lambda idx: abs(ALAW[idx]-value)) for value in wave))

    def payload(self, side):
        if self.enc[side] == PCMA:
            return self.tones[side]
        output = ctypes.create_string_buffer(1275)
        count = self.lib.opus_encode(self.encoder, self.tones[side], 960, output, len(output))
        assert count > 0, count
        return output.raw[:count]

    def decode(self, side, payload):
        if self.enc[side] == PCMA:
            assert len(payload) == 160
            return [ALAW[value] for value in payload]
        output = (ctypes.c_int16 * 1920)()
        assert self.lib.opus_decode(self.decoder, payload, len(payload), output, 960, 0) == 960
        return output[::2]

    def sample(self):
        frames = 30
        received = [[], []]
        ticks = [960 if encoding == OPUS else 160 for encoding in self.enc]
        for index in range(frames + 5):
            if index < frames:
                for side, endpoint in enumerate(self.sockets):
                    offset = self.offset + index
                    header = struct.pack("!BBHII", 0x80, self.pt[side], 100 + offset, offset * ticks[side], 1000 + side)
                    endpoint.sendto(header + self.payload(side), (self.relay_address, self.relay[side]))
            time.sleep(.020)
            for side, endpoint in enumerate(self.sockets):
                while True:
                    try:
                        packet, addr = endpoint.recvfrom(4096)
                    except BlockingIOError:
                        break
                    assert addr == (self.relay_address, self.relay[side]) and len(packet) > 12
                    assert packet[0] == 0x80 and packet[1] & 127 == self.pt[side], packet[:12]
                    received[side].append((*struct.unpack_from("!HII", packet, 2), self.decode(side, packet[12:])))
        self.offset += frames
        stamps = []
        for side, endpoint in enumerate(self.rtcp):
            stamp = struct.pack("!II", 0xe0000000 + self.offset, side + 1)
            stamps.append(stamp)
            report = struct.pack("!BBHI", 0x80, 200, 6, 1000 + side) + stamp
            report += struct.pack("!III", self.offset * ticks[side], self.offset, self.offset * 100)
            endpoint.sendto(report, (self.relay_address, self.relay[side] + 1))
        evidence = []
        for side, packets in enumerate(received):
            assert frames-2 <= len(packets) <= frames+1, (side, len(packets))
            assert len({p[2] for p in packets}) == 1
            previous = self.last_header[side]
            startup_step = None
            for index, packet in enumerate(packets):
                if previous is not None:
                    assert (packet[0] - previous[0]) % 65536 == 1 and packet[2] == previous[2]
                    step = (packet[1] - previous[1]) % (1 << 32)
                    if self.last_header[side] is None and index == 1:
                        startup_step = step
                    else:
                        assert step == ticks[side], (side, previous, packet[:3])
                previous = packet[:3]
            self.last_header[side] = previous
            wave = [value for packet in packets[4:] for value in packet[3]]
            assert max(wave)-min(wave) > 4000
            rate = ticks[side]*50
            rises = sum(a <= 0 < b for a, b in zip(wave, wave[1:]))
            hz = round(rises*rate/len(wave), 1)
            assert abs(hz-FREQUENCIES[1-side]) < 12, (side, hz)
            report, peer = self.rtcp[side].recvfrom(4096)
            assert peer == (self.relay_address, self.relay[side] + 1) and len(report) >= 28
            assert report[1] == 200 and report[8:16] == stamps[1-side]
            evidence.append({"pt": self.pt[side], "packets": len(packets), "timestamp_step": ticks[side],
                             "initial_timestamp_step": startup_step,
                             "ssrc": packets[0][2], "received_tone_hz": hz, "rtcp_sr_ntp": report[8:16].hex()})
        return evidence


def check(port, opus_side, stack):
    call_id = f"opus-{uuid4().hex}"
    enc = (OPUS, PCMA) if opus_side == 0 else (PCMA, OPUS)
    pt = [111 if enc[0] == OPUS else 8, None]
    relay = [None, None]

    def ng(command, side=0, **opts):
        return exchange({"command": command, "call-id": call_id, "from-tag": TAGS[side],
                         "to-tag": TAGS[1-side], **opts}, port=port)

    def state():
        reply = ng("query", **{"codec-usage": 1, "codec-reservation": 1})
        assert reply["result"] == "ok", reply
        assert reply["codec-usage"] == reply["codec-reservation"] == ZERO, reply
        return [[(s["local port"], s.get("endpoint")) for s in reply["tags"][tag]["medias"][0]["streams"]]
                for tag in TAGS]

    def initial(side):
        name = enc[side].split("/")[0]
        other = OPUS if enc[1-side] == OPUS else "PCMA"
        return {"codec-transaction": 1, "codec-final": side, "replace": ["origin-full"],
                "flags": ["strict-payloads"], "codec": {"strip": ["full"], "except": [name], "mask": [name],
                "transcode": [other]}, "sdp": sdp(side, pt[side], enc[side], 1)}

    try:
        for side, command in enumerate(("offer", "answer")):
            reply = ng(command, **initial(side))
            assert reply.get("strict-payloads") == 1, reply
            selected, relay[1-side] = advertised(reply, enc[1-side])
            if side == 0:
                pt[1] = selected
            else:
                assert selected == pt[0], (selected, pt)
        identity = state()
        assert [streams[0][0] for streams in identity] == relay
        audio = Audio(stack, enc, pt, relay)
        evidence = {"established": audio.sample()}
        competing = dict(initial(0), command="offer", **{"call-id": call_id+"-quota", "from-tag": "other"})
        refused = exchange(competing, port=port)
        assert refused == {"result": "error", "error-reason": "Codec transcoding session limit reached"}, refused
        assert exchange({"command": "list", "limit": 3}, port=port)["calls"] == [call_id]

        for i, first in enumerate((opus_side, 1-opus_side)):
            second = 1-first
            generation = 2 + i*2
            proposal = sdp(first, pt[first], enc[first], generation, mixed=True)

            def prepare(body, txn):
                return ng("offer", first, **{"codec-transaction": txn, "codec-defer": 1,
                          "codec-project-negotiated": 1, "replace": ["origin"], "sdp": body})

            def settle(body, txn):
                return ng("answer", first, **{"codec-transaction": txn, "codec-final": 1,
                          "replace": ["origin"], "sdp": body})

            if first == opus_side:
                for bad in ("PCMU/8000", "opus/8000/2", "opus/48000/1"):
                    assert prepare(proposal.replace(OPUS, bad), generation)["result"] == "error"
                changed_fmtp = proposal.replace("a=sendrecv", f"a=fmtp:{pt[first]} stereo=1\r\na=sendrecv")
                assert prepare(changed_fmtp, generation)["result"] == "error"
                wrong = 112 if pt[first] != 112 else 113
                assert prepare(sdp(first, wrong, OPUS, generation), generation)["result"] == "error"
            answer = sdp(second, pt[second], enc[second], generation, mixed=True)
            prepared = prepare(proposal, generation)
            assert advertised(prepared, enc[second], "prepared") == (pt[second], relay[second])
            assert prepare(proposal, generation) == prepared
            evidence[f"pending-{first}"] = audio.sample()
            assert state() == identity
            assert ng("codec abort", first, **{"codec-transaction": generation})["codec-phase"] == "aborted"
            evidence[f"aborted-{first}"] = audio.sample()
            assert state() == identity
            assert advertised(prepare(proposal, generation+1), enc[second], "prepared") == (pt[second], relay[second])
            if second == opus_side:
                assert settle(answer.replace(OPUS, "opus/48000/1"), generation+1)["result"] == "error"
            committed = settle(answer, generation+1)
            assert advertised(committed, enc[first], "committed") == (pt[first], relay[first])
            assert settle(answer, generation+1) == committed
            evidence[f"committed-{first}"] = audio.sample()
            assert state() == identity
        return {"codecs": enc, "payloads": pt, "relay_ports": relay, "g729_units": ZERO,
                "quota_refusal": refused, "media": evidence}
    finally:
        deleted = ng("delete", **{"delete delay": 0})
        assert deleted["result"] == "ok", deleted
        assert exchange({"command": "list", "limit": 3}, port=port)["calls"] == []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    results = []
    for side in (0, 1):
        with ExitStack() as stack:
            results.append(check(args.port, side, stack))
    print(json.dumps(results, indent=2))
