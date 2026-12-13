"""Check lock release and media continuity after controlled allocation failures."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import sys
import time

fixture = run_path(str(Path(__file__).with_name("check-p2-recovery-reinvite.py")))
sip, rack = fixture["sip"], fixture["rack"]
point = os.environ["LUMINOR_LAB_RECOVERY_ALLOC"]


def assert_fault(previous):
    marker = f"luminor lab allocation failure at {point}"
    deadline = time.monotonic() + 2
    while Path("opensips.log").read_text().count(marker) == previous and time.monotonic() < deadline:
        time.sleep(.02)
    assert Path("opensips.log").read_text().count(marker) == previous + 1


def expect_silence(call):
    assert not select.select([leg.sip for leg in call.legs], [], [], .25)[0]


def probe(side):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40
        marker = f"luminor lab allocation failure at {point}"
        log = Path("opensips.log")
        previous = log.read_text().count(marker)
        cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendonly"))
        if point.startswith("cancel"):
            pending = sip.forwarded_invite(origin, peer, call_id=peer.call_id)
            peer.send_reply(pending, "180 Ringing")
            sip.expect(origin.sip, "SIP/2.0", status=180, cseq=f"{cseq} INVITE", call_id=origin.call_id)
            origin.send_request("CANCEL", cseq=cseq, branch=branch)
        assert_fault(previous)
        expect_silence(call)
        call.sample("after-allocation")
        assert call.received["after-allocation"] == [8, 8]
        if point.startswith("cancel"):
            # The destination remains free to finish the INVITE transaction.
            peer.send_reply(pending, "488 Not Acceptable Here")
            sip.expect(peer.sip, "ACK", call_id=peer.call_id,
                       cseq=pending.fields["cseq"].replace("INVITE", "ACK"))
            sip.expect(origin.sip, "SIP/2.0", status=488, cseq=f"{cseq} INVITE", call_id=origin.call_id)
            origin.send_request("ACK", cseq=cseq, branch=branch)
        call.renegotiate(side, "hold")
        call.renegotiate(side, "resume")
        bye_cseq, _ = origin.send_request("BYE")
        bye = sip.expect(peer.sip, "BYE", call_id=peer.call_id)
        peer.send_reply(bye, "200 OK")
        sip.expect(origin.sip, "SIP/2.0", status=200, cseq=f"{bye_cseq} BYE", call_id=origin.call_id)
        fixture["wait_deletion"]()
        print(json.dumps({"side": side, "point": point, "call_ids": [leg.call_id for leg in call.legs],
                          "peer": peer.address, "origin": origin.address, "cseq": cseq,
                          "rtp": call.received, "sessions_remaining": 0}), flush=True)


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(rows) == 2 and {row["side"] for row in rows} == {0, 1}
    assert all(row["point"] == point for row in rows)
    marker = f"luminor lab allocation failure at {point}"
    assert (directory / "opensips.log").read_text().count(marker) == len(rows)
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    for row in rows:
        mine, theirs = (row["call_ids"][i] for i in (row["side"], 1 - row["side"]))
        send, = [f["frame"] for f in frames if f["call_id"] == mine and f["method"] == "INVITE"
                 and f["source"] == row["origin"] and f["cseq"] == row["cseq"]]
        later = [f["frame"] for f in frames if f["call_id"] == mine and f["method"] == "INVITE"
                 and f["source"] == row["origin"] and f["cseq"] == row["cseq"] + 1]
        assert len(later) == 1
        egress = "CANCEL" if point.startswith("cancel") else "INVITE"
        assert not any(f["call_id"] == theirs and f["method"] == egress and f["status"] is None
                       and send < f["frame"] < later[0] for f in frames)
    print(json.dumps({"verified": len(rows), "allocation_point": point}))


if len(sys.argv) > 1:
    audit(Path(sys.argv[2]))
else:
    for side in (0, 1):
        probe(side)
