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
    bye_cseq, branch = origin.send_request("BYE")
    relay_bye = sip.expect(peer.sip, "BYE", call_id=peer.call_id)
    if delayed_invite_ack is not None:
        origin.send_request("BYE", cseq=bye_cseq, branch=branch)
        not_before = time.monotonic() + (.2 if origin.side == 0 else 5.4)
        while time.monotonic() < not_before:
            if select.select([peer.sip], [], [], max(0, not_before - time.monotonic()))[0]:
                message = sip.Message.receive(peer.sip, 0)
                assert message.method == "BYE" and message.fields["cseq"] == relay_bye.fields["cseq"]
        origin.send_request("ACK", cseq=delayed_invite_ack)
        time.sleep(.25)
    peer.send_reply(relay_bye, "200 OK")
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{bye_cseq} BYE", status=200, call_id=origin.call_id)
    if delayed_invite_ack is not None:
        origin.send_request("BYE", cseq=bye_cseq, branch=branch)
        sip.expect(origin.sip, "SIP/2.0", cseq=f"{bye_cseq} BYE", status=200, call_id=origin.call_id)
    fixture["wait_deletion"]()


def probe(side, mode):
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

        dispatched = mode != "before-ack"
        offers = {}
        if dispatched:
            confirmations = fixture["confirmations"]()
            origin.send_request("ACK", cseq=cseq)
            offers = fixture["receive_offers"](call)
            fixture["reply_and_ack"](origin, offers[side], True)
            if mode == "committed":
                fixture["reply_and_ack"](peer, offers[1 - side], True)
                fixture["wait_for_confirmation"](confirmations)
                call.sample("after-commit")
                assert call.received["after-commit"] == [sip.WIDTH, sip.WIDTH]
        close_dialog(origin, peer, None if dispatched else cseq)
        if mode == "one-answer":
            fixture["reply_and_ack"](peer, offers[1 - side], True)
        elif not dispatched:
            origin.send_request("ACK", cseq=cseq)
        assert not select.select([peer.sip], [], [], 1.1)[0]
        assert not sip.request("list")["calls"]
        print(json.dumps({"side": side, "mode": mode, "original_invite_cseq": cseq,
                          "calls": [leg.call_id for leg in call.legs],
                          "addresses": [leg.address for leg in call.legs], "rtp": call.received, "sessions_remaining": 0}),
              flush=True)


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert {(row["mode"], row["side"]) for row in rows} == {(mode, side) for mode in modes for side in (0, 1)}
    assert len(rows) == 2 * len(modes)
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    payloads = [(int(frame), (destination, port), bytes.fromhex(payload))
                for frame, _, destination, _, port, payload in
                (line.split("\t") for line in (directory / "signaling-wire.tsv").read_text().splitlines())]
    sip_calls = [[f for f in frames if f["call_id"] in row["calls"]] for row in rows]
    boundaries = [call[0]["frame"] for call in sip_calls] + [payloads[-1][0] + 1]
    for index, row in enumerate(rows):
        sbc = "192.168.56.20"
        wire = sip_calls[index]
        ingress = [f for f in wire if f["method"] == "BYE" and f["status"] is None and f["dest"] == sbc]
        bye_in = ingress[0]
        egress = [f for f in wire if f["method"] == "BYE" and f["status"] is None and f["source"] == sbc]
        assert egress and len({(f["call_id"], f["cseq"]) for f in egress}) == 1
        assert not any(f["method"] == "INVITE" and f["status"] is None and f["source"] == sbc
                       and f["frame"] > bye_in["frame"] for f in wire)
        source = row["addresses"][row["side"]]
        outcomes = [f for f in wire if f["method"] == "BYE" and f["cseq"] == bye_in["cseq"]
                    and f["dest"] == source and f["status"] is not None]
        assert outcomes and all(f["status"] == 200 for f in outcomes)
        if row["mode"] == "before-ack":
            assert len(ingress) == 3 and all(f["cseq"] == bye_in["cseq"] for f in ingress)
            assert len(outcomes) == 2 and ingress[1]["frame"] < outcomes[0]["frame"] < ingress[2]["frame"] < outcomes[1]["frame"]
            assert any(f["method"] == "ACK" and f["cseq"] == row["original_invite_cseq"]
                       and f["source"] == source and bye_in["frame"] < f["frame"] < outcomes[0]["frame"]
                       for f in wire)
        else:
            assert len(ingress) == 1
        commits = [frame for frame, _, data in payloads if boundaries[index] <= frame < boundaries[index + 1]
                   and b"17:codec-transactioni3e" in data]
        if row["mode"] == "committed":
            assert commits and max(commits) < bye_in["frame"]
            assert row["rtp"]["after-commit"] == [sip.WIDTH, sip.WIDTH]
        else:
            assert not commits
        ng_ids = set()
        for frame, node, data in payloads:
            if boundaries[index] <= frame < bye_in["frame"] and b"17:codec-transactioni2e" in data:
                match = re.search(rb"7:call-id(\d+):", data)
                if match:
                    ng_ids.add((node, data[match.start():match.end() + int(match[1])]))
        (expected_node, expected_id), = ng_ids
        deletes = [node for frame, node, data in payloads
                   if bye_in["frame"] < frame < boundaries[index + 1] and
                   b"7:command6:delete" in data and expected_id in data]
        assert deletes == [expected_node], deletes


dispatched_only = os.environ.get("LUMINOR_RECOVERY_BYE_DISPATCHED")
if dispatched_only is None:
    modes = ("before-ack", "one-answer", "committed")
else:
    modes = ("one-answer" if dispatched_only == "1" else "before-ack",)
if len(sys.argv) > 1:
    audit(Path(sys.argv[2]))
else:
    for mode in modes:
        for side in (0, 1):
            probe(side, mode)
