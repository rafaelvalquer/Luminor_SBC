#!/usr/bin/env python3
"""Check global PRACK selection on a bridge profile in the isolated W2 lab."""

from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path


FIXTURE = run_path(str(Path(__file__).with_name("check-p2-fixed-reliable-final.py")))
SIP = FIXTURE["SIP"]
EXPECT = SIP["expect"]


def check_initial(call):
    caller, callee = call.legs
    caller.origin = f"<sip:6000@{caller.address}>;tag={caller.local_tag}"
    seq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"), headers=("Supported: 100rel",))
    invite = SIP["forwarded_invite"](caller, callee)
    callee.relay_port = SIP["validate_sdp"](invite.body, "sendrecv")
    callee.call_id = invite.fields["call-id"]
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = SIP["contact"](invite.fields)
    callee.route = invite.fields.get("record-route")

    response_body = callee.sdp("sendrecv")
    rseq = 2011
    callee.send_reply(invite, "183 Session Progress", body=response_body,
                      headers=("Require: 100rel", f"RSeq: {rseq}"))
    early = EXPECT(caller.sip, "SIP/2.0", status=183, cseq=f"{seq} INVITE", call_id=caller.call_id)
    assert "100rel" in early.fields["require"]
    caller.relay_port = SIP["validate_sdp"](early.body, "sendrecv")
    caller.destination = early.fields["to"]
    caller.uri = SIP["contact"](early.fields)
    caller.route = early.fields.get("record-route")
    FIXTURE["prack_reply"](caller, callee, seq, invite, early, rseq)
    call.session_ids = SIP["request"]("list")["calls"]
    assert len(call.session_ids) == 1
    call.sample("initial-after-prack")

    callee.send_reply(invite, "200 OK", body=response_body)
    final = EXPECT(caller.sip, "SIP/2.0", status=200, cseq=f"{seq} INVITE", call_id=caller.call_id)
    if final.body:
        assert SIP["validate_sdp"](final.body, "sendrecv") == caller.relay_port
    caller.send_request("ACK", cseq=seq)
    EXPECT(callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)
    call.sample("initial-after-ack")


def check_reoffer(call, side):
    origin, peer = call.legs[side], call.legs[1 - side]
    seq, _ = origin.send_request("INVITE", body=origin.sdp("sendrecv"), headers=("Supported: 100rel",))
    invite = SIP["forwarded_invite"](origin, peer, call_id=peer.call_id)
    assert SIP["validate_sdp"](invite.body, "sendrecv") == peer.relay_port
    early = FIXTURE["provisional"](origin, peer, seq, invite, 8, 2012 + side)
    assert SIP["validate_sdp"](early.body, "sendrecv") == origin.relay_port
    prack, final = FIXTURE["RELIABLE"]["crossed_invite_final"](origin, peer, seq, invite, early, 2012 + side)
    assert prack["status"] == 200 and prack["forwarded_racks"] == [prack["expected_rack"]]
    assert final.status == 200 and not final.body
    origin.send_request("ACK", cseq=seq)
    call.sample(f"reinvite-{side}-after-ack")


def main():
    with ExitStack() as stack:
        call = SIP["Call"](stack)
        check_initial(call)
        for side in (0, 1):
            check_reoffer(call, side)
        assert all(packets == [SIP["WIDTH"]] * 2 for packets in call.received.values())
        call.finish()
        print(json.dumps({"initial_prack": 200, "reinvite_prack": [200, 200], "rtp": call.received,
                          "rtcp_bidirectional": True, "sessions_remaining": 0}))


if __name__ == "__main__":
    main()
