"""Verify teardown after a pre-transport re-INVITE failure in the isolated lab."""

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
stage = os.environ["LUMINOR_LAB_LOCAL_SEND_FAILURE"]
side_under_test = int(os.environ["LUMINOR_LAB_LOCAL_SEND_SIDE"])


def wait_marker(log, previous):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if log.read_text().count("luminor lab local send failure") == previous + 1:
            return
        time.sleep(.02)
    raise AssertionError("instrumentation did not reach the send operation")


def probe(side):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10
        log = Path("opensips.log")
        previous = log.read_text().count("luminor lab local send failure")
        invite, branch = origin.send_request("INVITE", body=origin.sdp("sendonly"))
        sip.expect(origin.sip, "SIP/2.0", status=100, cseq=f"{invite} INVITE", call_id=origin.call_id)
        wait_marker(log, previous)
        origin.send_request("CANCEL", cseq=invite, branch=branch)
        sip.expect(origin.sip, "SIP/2.0", status=200, cseq=f"{invite} CANCEL", call_id=origin.call_id)
        if stage == "after-final":
            final = sip.expect(origin.sip, "SIP/2.0", status=503, cseq=f"{invite} INVITE", call_id=origin.call_id)
            status = final.status
        else:
            status = None
        bye, _ = origin.send_request("BYE")
        deadline = time.monotonic() + 4
        seen_bye = False
        local_bye = False
        while not (seen_bye and local_bye and status):
            active = select.select([origin.sip, peer.sip], [], [], max(0, deadline - time.monotonic()))[0]
            assert active, ("timed out", seen_bye, local_bye, status)
            for channel in active:
                msg = sip.Message.receive(channel, 0)
                if channel is peer.sip:
                    assert msg.fields["call-id"] == peer.call_id
                    assert msg.method == "BYE", (msg.method, msg.fields["cseq"])
                    peer.send_reply(msg, "200 OK")
                    seen_bye = True
                elif msg.fields["cseq"] == f"{bye} BYE":
                    assert msg.status == 200
                    local_bye = True
                else:
                    assert msg.fields["cseq"] == f"{invite} INVITE"
                    assert msg.status in (487, 503), msg.start
                    assert status is None or status == msg.status, (status, msg.status)
                    status = msg.status
        origin.send_request("ACK", cseq=invite, branch=branch)
        fixture["wait_deletion"]()
        print(json.dumps({"side": side, "mode": stage, "invite": invite, "bye": bye, "status": status,
                          "addresses": [leg.address for leg in call.legs],
                          "call_ids": [leg.call_id for leg in call.legs], "sessions_remaining": 0}),
              flush=True)


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(rows) == 1 and rows[0]["side"] == side_under_test
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    for row in rows:
        side = row["side"]
        assert row["status"] == (487 if stage == "before-final" else 503), row
        src, dst = row["addresses"][side], row["addresses"][1 - side]
        left, right = row["call_ids"][side], row["call_ids"][1 - side]
        invite, = [f["frame"] for f in frames if f["call_id"] == left and f["source"] == src and
                   f["method"] == "INVITE" and f["status"] is None and f["cseq"] == row["invite"]]
        cancel, = [f["frame"] for f in frames if f["call_id"] == left and f["source"] == src and
                   f["method"] == "CANCEL" and f["status"] is None]
        assert invite < cancel
        later = [f for f in frames if f["frame"] > invite]
        messages = [f for f in later if f["call_id"] == right and f["dest"] == dst and f["status"] is None]
        assert messages and {f["method"] for f in messages} == {"BYE"}, messages
        assert len({f["cseq"] for f in messages}) == 1
        finals = [f for f in later if f["call_id"] == left and f["cseq"] == row["invite"] and
                  f["method"] == "INVITE" and (f["status"] or 0) >= 200]
        assert {f["status"] for f in finals} == {row["status"]}, finals
        local_bye, = [f["frame"] for f in later if f["call_id"] == left and f["cseq"] == row["bye"] and
                       f["source"] == src and f["method"] == "BYE" and f["status"] is None]
        assert (local_bye < finals[0]["frame"]) == (stage == "before-final")
        assert any(f["call_id"] == right and f["source"] == dst and f["status"] == 200 and
                   f["method"] == "BYE" for f in later)
        assert any(f["call_id"] == left and f["source"] == src and f["cseq"] == row["invite"] and
                   f["method"] == "ACK" for f in later)
    print(json.dumps({"verified": len(rows), "stage": stage}))


if len(sys.argv) > 1:
    audit(Path(sys.argv[2]))
else:
    probe(side_under_test)
