#!/usr/bin/env python3
"""Verify G.711/G.729 offer and answer composition in an isolated RTPengine."""

import argparse
import json
from uuid import uuid4

from rtpengine_ng import exchange


PAYLOADS = {0: "PCMU/8000", 8: "PCMA/8000", 9: "G722/8000", 18: "G729/8000",
            101: "telephone-event/8000", 111: "opus/48000/2"}


def sdp(payloads, address, port, *, version=1):
    media = " ".join(map(str, payloads))
    lines = ["v=0", f"o=- 1 {version} IN IP4 {address}", "s=-", f"c=IN IP4 {address}",
             "t=0 0", f"m=audio {port} RTP/AVP {media}"]
    lines.extend(f"a=rtpmap:{pt} {PAYLOADS[pt]}" for pt in payloads)
    return "\r\n".join(lines) + "\r\n"


def audio_payloads(body):
    media, = [line.split() for line in body.splitlines() if line.startswith("m=audio ")]
    return [int(pt) for pt in media[3:]]


def negotiate(port, payloads, codec, *, reverse=None):
    identity = {"call-id": f"luminor-codec-check-{uuid4().hex}", "from-tag": "source"}
    try:
        offer = exchange({
            **identity, "command": "offer", "codec": codec, "sdp": sdp(payloads, "127.0.0.2", 30200),
        }, port=port)
        assert offer["result"] == "ok", offer
        answer = exchange({
            **identity, "command": "answer", "to-tag": "destination", "sdp": sdp([18], "127.0.0.3", 30400),
        }, port=port)
        assert answer["result"] == "ok", answer
        initial = audio_payloads(offer["sdp"]), audio_payloads(answer["sdp"])
        if reverse is None:
            return initial

        reversed_dialog = {"call-id": identity["call-id"], "from-tag": "destination", "to-tag": "source"}
        reoffer = exchange({
            **reversed_dialog, "command": "offer", "codec": reverse,
            "sdp": sdp([18], "127.0.0.3", 30400, version=2),
        }, port=port)
        assert reoffer["result"] == "ok", reoffer
        reverse_offer = audio_payloads(reoffer["sdp"])
        reverse_answer = None
        if reverse_offer == [payloads[0]]:
            reply = exchange({
                **reversed_dialog, "command": "answer", "sdp": sdp(payloads, "127.0.0.2", 30200, version=2),
            }, port=port)
            assert reply["result"] == "ok", reply
            reverse_answer = audio_payloads(reply["sdp"])
        return initial, (reverse_offer, reverse_answer)
    finally:
        deleted = exchange({**identity, "command": "delete"}, port=port)
        assert deleted["result"] == "ok", deleted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True, help="NG port of a clean lab daemon on loopback")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("use a dedicated lab port between 1024 and 65535")
    listing = {"command": "list", "limit": 1}
    before = exchange(listing, port=args.port)
    assert before["result"] == "ok" and before["calls"] == [], before

    results = []
    for source in (8, 0):
        name = PAYLOADS[source].split("/")[0]
        other = 0 if source == 8 else 8
        variants = [
            ([source], {"strip": ["full"], "except": [name]}, [18], [source]),
            ([source, 18], {"strip": ["all"], "except": [name]}, [18], [18]),
            ([source, 18], {"strip": ["full"], "except": [name]}, [18], [source]),
            ([other, source, 9, 18, 111, 101], {"strip": ["full"], "except": [name]}, [18], [source]),
        ]
        for given, flags, expected_offer, expected_answer in variants:
            codec = {"mask": [name], "transcode": ["G729"], **flags}
            offer, answer = negotiate(args.port, given, codec)
            outcome = {"source": name, "input": given, "codec": codec, "egress": offer, "answer": answer}
            assert (offer, answer) == (expected_offer, expected_answer), outcome
            results.append(outcome)

        forward = {"strip": ["full"], "except": [name], "mask": [name], "transcode": ["G729"]}
        inverse = {"strip": ["full"], "except": ["G729"], "mask": ["G729"], "transcode": [name]}
        for variant, policy, expected in (
            ("no-reverse-policy", {}, ([18], None)),
            ("same-policy", forward, ([18], None)),
            ("inverse-policy", inverse, ([source], [18])),
        ):
            initial, pair = negotiate(args.port, [source], forward, reverse=policy)
            outcome = {"source": name, "reoffer": variant, "egress": pair[0], "answer": pair[1]}
            assert initial == ([18], [source]) and pair == expected, (initial, outcome)
            results.append(outcome)

    after = exchange(listing, port=args.port)
    assert after["result"] == "ok" and after["calls"] == [], after
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
