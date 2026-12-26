"""Exercise the W2 journal and RTP/RTCP around a fixed-codec transaction."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from queue import Queue
from runpy import run_path
import struct

LAB = Path(__file__).resolve().parent
F = run_path(str(LAB / "check-transcode-profile-sip.py"))
SIP = F["SIP"]
EXPECT = SIP["expect"]
TRANSMIT = F["NG"]["transmit"]

def sample_rtcp(call, offset):
    reports = []
    for side, leg in enumerate(call.legs):
        ssrc = 0x417000 + side
        report = struct.pack("!BBH6I", 0x80, 200, 6, ssrc, 0xE0080000,
                             (offset + 2 + side) << 16, offset * 160,
                             offset + 40, (offset + 40) * 160)
        reports.append(report)
        leg.rtcp.sendto(report, (SIP["SBC"][0], leg.relay_port + 1))
    stats = []
    for side, leg in enumerate(call.legs):
        packet, source = leg.rtcp.recvfrom(2048)
        assert source == (SIP["SBC"][0], leg.relay_port + 1), (side, source)
        assert len(packet) >= 28 and packet[1] == 200, (side, packet.hex())
        expected_ntp = reports[1 - side][8:16]
        assert packet[8:16] == expected_ntp, (side, packet.hex(), expected_ntp.hex())
        stats.append({"port": source[1], "bytes": len(packet), "ntp": expected_ntp.hex()})
    return stats


def exercise(call, source, side, abort, sample):
    origin, peer = call.legs[side], call.legs[1 - side]
    payloads = (source, 18)
    ports = tuple(leg.relay_port for leg in call.legs)
    mixed = (101, payloads[side], 0 if source == 8 else 8)
    seq, branch = origin.send_request("INVITE", body=F["make_sdp"](origin, mixed))
    offer = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    assert SIP["validate_sdp"](offer.body, "sendrecv", payloads[1 - side]) == ports[1 - side]
    sample("pending")
    if abort:
        peer.send_reply(offer, "488 Not Acceptable Here")
    else:
        response = F["make_sdp"](peer, [payloads[1 - side]])
        peer.send_reply(offer, "200 OK", body=response)
    answer = EXPECT(origin.sip, "SIP/2.0", status=488 if abort else 200,
                    cseq=f"{seq} INVITE", call_id=origin.call_id)
    assert answer.fields["to"] == origin.destination
    if abort:
        assert not answer.body
    else:
        assert SIP["validate_sdp"](answer.body, "sendrecv", payloads[side]) == ports[side]
    origin.send_request("ACK", cseq=seq, branch=branch if abort else None)
    EXPECT(peer.sip, "ACK", cseq=offer.fields["cseq"].replace("INVITE", "ACK"),
           call_id=peer.call_id)
    sample("after-abort" if abort else "after-commit")


def verify(source, tones):
    codecs = ("alaw" if source == 8 else "mulaw", "g729")
    audio = [(tones / f"input.{codec}").read_bytes() for codec in codecs]
    results = []
    with ExitStack() as stack:
        # These additional calls use the profile's direct routes after API publication.
        call, _ = F["endpoints"](stack, source, False)
        F["establish"](call, source)

        def sample(phase):
            offset = len(results) * 40
            counts = TRANSMIT([leg.rtp for leg in call.legs],
                              [leg.relay_port for leg in call.legs], audio, Queue(),
                              offset=offset, frames=40,
                              payload_types=(source, 18), frame_lengths=(160, 20))
            assert all(entry["packets"] >= 38 and not entry["unexpected"]
                       and not entry["discontinuities"] for entry in counts), (phase, counts)
            rtcp = sample_rtcp(call, offset)
            item = {"law": source, "phase": phase, "rtp": counts, "rtcp": rtcp}
            print(json.dumps(item), flush=True)
            results.append(item)

        sample("before")
        exercise(call, source, 0, True, sample)
        exercise(call, source, 0, False, sample)
        exercise(call, source, 1, False, sample)
        call.finish()
        print(json.dumps({"law": source, "sessions_remaining": 0, "windows": len(results)}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tones", type=Path)
    args = parser.parse_args()
    for pt in (8, 0):
        verify(pt, args.tones)
