from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
from runpy import run_path
import select
import sys
import time

fixture = run_path(str(Path(__file__).with_name("check-p2-recovery-reinvite.py")))
sip, rack = fixture["sip"], fixture["rack"]


def close_dialog(origin, peer, delayed_invite_ack=None):
    bye_cseq, _ = origin.send_request("BYE")
    relay_bye = sip.expect(peer.sip, "BYE", call_id=peer.call_id)
    if delayed_invite_ack is not None:
        not_before = time.monotonic() + (.2 if origin.side == 0 else 5.4)
        while time.monotonic() < not_before:
            if select.select([peer.sip], [], [], max(0, not_before - time.monotonic()))[0]:
                message = sip.Message.receive(peer.sip, 0)
                assert message.method == "BYE" and message.fields["cseq"] == relay_bye.fields["cseq"]
        origin.send_request("ACK", cseq=delayed_invite_ack)
        time.sleep(.25)
    peer.send_reply(relay_bye, "200 OK")
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{bye_cseq} BYE", status=200, call_id=origin.call_id)
    fixture["wait_deletion"]()


def probe(side, dispatched):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10
        rseq = 1981 + side
        cseq, pending, early = fixture["send_hold_with_reliable_answer"](origin, peer, rseq)
        prack = rack.exchange_prack(origin, peer, f"{early.fields['rseq']} {cseq} INVITE",
                                    f"{rseq} {pending.fields['cseq']}")
        assert prack["status"] == 200
        peer.send_reply(pending, "488 Not Acceptable Here")
        peer_ack = sip.expect(peer.sip, "ACK", cseq=pending.fields["cseq"].replace("INVITE", "ACK"),
                              call_id=peer.call_id)
        assert peer_ack.fields["via"] == pending.fields["via"]
        final = sip.expect(origin.sip, "SIP/2.0", status=200, cseq=f"{cseq} INVITE",
                           call_id=origin.call_id)
        assert not final.body

        offers = {}
        if dispatched:
            origin.send_request("ACK", cseq=cseq)
            offers = fixture["receive_offers"](call)
            fixture["reply_and_ack"](origin, offers[side], True)
        close_dialog(origin, peer, None if dispatched else cseq)
        if dispatched:
            fixture["reply_and_ack"](peer, offers[1 - side], True)
        else:
            origin.send_request("ACK", cseq=cseq)
        assert not select.select([peer.sip], [], [], 1.1)[0]
        assert not sip.request("list")["calls"]
        print(json.dumps({"side": side, "dispatched": dispatched, "original_invite_cseq": cseq,
                          "calls": [leg.call_id for leg in call.legs],
                          "addresses": [leg.address for leg in call.legs], "sessions_remaining": 0}),
              flush=True)


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(rows) == (2 if "LUMINOR_RECOVERY_BYE_DISPATCHED" in os.environ else 4)
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    payloads = [(int(line.split("\t", 1)[0]), bytes.fromhex(line.rsplit("\t", 1)[1])) for line in
                (directory / "signaling-wire.tsv").read_text().splitlines()]
    assert not any(b"17:codec-transactioni3e" in data for _, data in payloads)
    sip_calls = [[f for f in frames if f["call_id"] in row["calls"]] for row in rows]
    boundaries = [call[0]["frame"] for call in sip_calls] + [payloads[-1][0] + 1]
    for index, row in enumerate(rows):
        sbc = "192.168.56.20"
        wire = sip_calls[index]
        bye_in, = [f for f in wire if f["method"] == "BYE" and f["status"] is None and f["dest"] == sbc]
        assert not any(f["method"] == "INVITE" and f["status"] is None and f["source"] == sbc
                       and f["frame"] > bye_in["frame"] for f in wire)
        source = row["addresses"][row["side"]]
        outcomes = [f for f in wire if f["method"] == "BYE" and f["cseq"] == bye_in["cseq"]
                    and f["dest"] == source and f["status"] is not None]
        assert outcomes and all(f["status"] == 200 for f in outcomes)
        if not row["dispatched"]:
            assert any(f["method"] == "ACK" and f["cseq"] == row["original_invite_cseq"]
                       and f["source"] == source and bye_in["frame"] < f["frame"] < outcomes[0]["frame"]
                       for f in wire)
        ng_ids = set()
        for frame, data in payloads:
            if boundaries[index] <= frame < bye_in["frame"] and b"17:codec-transactioni2e" in data:
                match = re.search(rb"7:call-id(\d+):", data)
                if match:
                    ng_ids.add(data[match.start():match.end() + int(match[1])])
        ng_id, = ng_ids
        assert any(bye_in["frame"] < frame < boundaries[index + 1] and b"7:command6:delete" in data
                   and ng_id in data for frame, data in payloads)


if len(sys.argv) > 1:
    audit(Path(sys.argv[2]))
else:
    modes = (os.environ["LUMINOR_RECOVERY_BYE_DISPATCHED"] == "1",) if (
        "LUMINOR_RECOVERY_BYE_DISPATCHED" in os.environ) else (False, True)
    for dispatched in modes:
        for side in (0, 1):
            probe(side, dispatched)
