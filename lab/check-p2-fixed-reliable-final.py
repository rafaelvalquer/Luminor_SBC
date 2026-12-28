#!/usr/bin/env python3
"""Verify bodyless reliable INVITE finals on a fixed G.711/G.729 profile."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from queue import Queue
from runpy import run_path
import select


LAB = Path(__file__).resolve().parent
FIXED = run_path(str(LAB / "check-transcode-profile-sip.py"))
SIP = FIXED["SIP"]
RELIABLE = run_path(str(LAB / "check-p2-deferred-reinvite-sip-reliable-media.py"))
SAMPLE = FIXED["NG"]["transmit"]
SAMPLE_RTCP = run_path(str(LAB / "check-w2-fixed-transcode-media.py"))["sample_rtcp"]


def begin(call, law, side):
    origin, peer = call.legs[side], call.legs[1 - side]
    payloads = (law, 18)
    alternate_law = 0 if law == 8 else 8
    cseq, branch = origin.send_request(
        "INVITE", body=FIXED["make_sdp"](origin, [101, payloads[side], alternate_law]),
        headers=("Supported: 100rel",),
    )
    invite = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    assert SIP["validate_sdp"](invite.body, "sendrecv", payloads[1 - side]) == peer.relay_port
    return origin, peer, cseq, branch, invite


def send_provisional(peer, invite, payload, rseq, *, change_port=False):
    body = FIXED["make_sdp"](peer, [payload]) if payload is not None else ""
    if change_port:
        port = peer.rtp.getsockname()[1]
        original = f"m=audio {port} "
        assert body.count(original) == 1
        body = body.replace(original, f"m=audio {port + 30} ", 1)
    peer.send_reply(invite, "183 Session Progress", body=body,
                    headers=("Require: 100rel", f"RSeq: {rseq}"))


def provisional(origin, peer, cseq, invite, payload, rseq):
    send_provisional(peer, invite, payload, rseq)
    early = SIP["expect"](origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE",
                          status=183, call_id=origin.call_id)
    assert "100rel" in early.fields["require"]
    return early


def prack_reply(origin, peer, cseq, invite, early, rseq):
    prack = RELIABLE["rack"].exchange_prack(origin, peer, f"{early.fields['rseq']} {cseq} INVITE",
                                             f"{rseq} {invite.fields['cseq']}")
    assert prack["status"] == 200 and prack["forwarded_racks"] == [prack["expected_rack"]]


def reject(call, law, side, control):
    origin, peer, cseq, branch, invite = begin(call, law, side)
    rseq = 1801 + side
    payloads = (law, 18)
    body = ""
    if control == "same-rseq-without-sdp":
        early = provisional(origin, peer, cseq, invite, None, rseq)
        assert not early.body
        prack_reply(origin, peer, cseq, invite, early, rseq)
    if control == "provisional-with-rejected-port":
        send_provisional(peer, invite, payloads[1 - side], rseq, change_port=True)
        assert not select.select([origin.sip], [], [], .3)[0], "provisional leaked after rejected COMMIT"
    if control == "wrong-final-payload":
        early = provisional(origin, peer, cseq, invite, payloads[1 - side], rseq)
        assert SIP["validate_sdp"](early.body, "sendrecv", payloads[side]) == origin.relay_port
        prack_reply(origin, peer, cseq, invite, early, rseq)
        body = FIXED["make_sdp"](peer, [101])
    peer.send_reply(invite, "200 OK", body=body)
    FIXED["finish_rejected_answer"](peer, invite, origin, cseq, branch, established=True)
    return {"law": law, "offerer": side, "control": control, "invite_status": 488, "sessions_remaining": 0}


def cancel_pending(origin, peer, cseq, branch, invite):
    origin.send_request("CANCEL", cseq=cseq, branch=branch)
    cancel = SIP["expect"](peer.sip, "CANCEL", cseq=invite.fields["cseq"].replace("INVITE", "CANCEL"),
                           call_id=peer.call_id)
    assert cancel.fields["via"] == invite.fields["via"]
    peer.send_reply(cancel, "200 OK")
    SIP["expect"](origin.sip, "SIP/2.0", cseq=f"{cseq} CANCEL", status=200, call_id=origin.call_id)


def probe(law, side, crossed, tones, *, cancel_accepted=False, min_spacing=False, strict_order=True):
    payloads = (law, 18)
    codecs = ("alaw" if law == 8 else "mulaw", "g729")
    audio = [(tones / f"input.{codec}").read_bytes() for codec in codecs]
    with ExitStack() as stack:
        call, _ = FIXED["endpoints"](stack, law, False)
        FIXED["establish"](call, law)
        ports = [leg.relay_port for leg in call.legs]
        windows = {}

        def sample(label):
            result = SAMPLE([leg.rtp for leg in call.legs], ports, audio, Queue(),
                            offset=len(windows) * 12, frames=12, payload_types=payloads,
                            frame_lengths=(160, 20), min_spacing=min_spacing)
            assert all(row["packets"] >= 11 and not row["unexpected"]
                       and (not strict_order or not row["discontinuities"]) for row in result), (label, result)
            SAMPLE_RTCP(call, len(windows) * 12)
            windows[label] = [row["packets"] for row in result]

        sample("before")
        origin, peer, cseq, branch, invite = begin(call, law, side)
        sample("pending")
        rseq = 1801 + side
        early = provisional(origin, peer, cseq, invite, payloads[1 - side], rseq)
        assert SIP["validate_sdp"](early.body, "sendrecv", payloads[side]) == origin.relay_port
        if crossed:
            prack, final = RELIABLE["crossed_invite_final"](origin, peer, cseq, invite, early, rseq)
            assert prack["status"] == 200 and prack["forwarded_racks"] == [prack["expected_rack"]]
        else:
            prack_reply(origin, peer, cseq, invite, early, rseq)
            sample("after-prack")
            if cancel_accepted:
                cancel_pending(origin, peer, cseq, branch, invite)
                sample("cancel-pending")
            peer.send_reply(invite, "200 OK")
            final = SIP["expect"](origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE",
                                   status=200, call_id=origin.call_id)
        assert final.status == 200 and not final.body
        origin.send_request("ACK", cseq=cseq)
        if not crossed:
            SIP["expect"](peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"),
                          call_id=peer.call_id)
        sample("settled")
        if crossed or cancel_accepted:
            call.finish()
        else:
            print(json.dumps(reject(call, law, side, "same-rseq-without-sdp")), flush=True)
    result = {"law": law, "offerer": side, "final_before_prack": crossed, "invite_status": 200,
              "windows": windows, "rtcp_bidirectional": True, "sessions_remaining": 0}
    if cancel_accepted:
        result["cancel_status"] = 200
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tones", type=Path)
    parser.add_argument("--cancel-accepted", action="store_true",
                        help="send CANCEL after PRACK and let the peer accept the INVITE")
    args = parser.parse_args()
    if args.cancel_accepted:
        for law in (8, 0):
            for side in (0, 1):
                print(json.dumps(probe(law, side, False, args.tones, cancel_accepted=True)), flush=True)
        return
    for law in (8, 0):
        for side in (0, 1):
            for crossed in (False, True):
                print(json.dumps(probe(law, side, crossed, args.tones)), flush=True)
        for control in ("without-provisional", "provisional-with-rejected-port", "wrong-final-payload"):
            with ExitStack() as stack:
                call, _ = FIXED["endpoints"](stack, law, False)
                FIXED["establish"](call, law)
                print(json.dumps(reject(call, law, 0, control)), flush=True)


if __name__ == "__main__":
    main()
