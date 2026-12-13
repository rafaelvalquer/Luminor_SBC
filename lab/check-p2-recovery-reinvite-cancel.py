"""Validate CANCEL races and recovery after applied media in an isolated SIP lab."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
from runpy import run_path
import select
import socket
import sys
import time

import sip_cancel

fixture = run_path(str(Path(__file__).with_name("check-p2-recovery-reinvite.py")))
sip, rack = fixture["sip"], fixture["rack"]


def send_pending(origin, peer):
    cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendonly"))
    invite = sip.forwarded_invite(origin, peer, call_id=peer.call_id)
    assert sip.validate_sdp(invite.body, "sendonly") == peer.relay_port
    peer.send_reply(invite, "180 Ringing")
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=180, call_id=origin.call_id)
    return cseq, invite, branch


def cancel_pending(origin, peer, cseq, invite, branch):
    origin.send_request("CANCEL", cseq=cseq, branch=branch)
    cancel = sip.expect(peer.sip, "CANCEL", cseq=invite.fields["cseq"].replace("INVITE", "CANCEL"),
                        call_id=peer.call_id)
    assert cancel.fields["via"] == invite.fields["via"]
    peer.send_reply(cancel, "200 OK")
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} CANCEL", status=200, call_id=origin.call_id)


def initial_control():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as origin, \
            socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        origin.bind(("192.168.56.10", 5060))
        origin.connect(sip.SBC)
        peer.bind(("192.168.56.30", 5060))
        origin.settimeout(4)
        peer.settimeout(4)
        setup = sip_cancel.invite("7000", origin.getsockname()[0])
        origin.send(setup[0])
        pending = peer.recvfrom(8192)
        sip_cancel.answer(peer, *pending, "180 Ringing", tag=True)
        peer_id = sip_cancel.cancel_pending(origin, peer, setup, pending)
        fixture["wait_deletion"]()
        peer_cseq = int(sip_cancel.reply_fields(pending[0])["cseq"].split()[1])
        print(json.dumps({"side": 0, "mode": "initial", "call_ids": [setup[3].split(": ", 1)[1], peer_id],
                          "addresses": ["192.168.56.10", "192.168.56.30"], "cseq": 1,
                          "peer_cseq": peer_cseq, "final": 487, "recovery_cseqs": [],
                          "sessions_remaining": 0}), flush=True)


def probe(side, mode):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + 10 * side
        premature_ack = mode == "premature-ack"
        applied = mode not in ("before-media", "premature-ack")
        accepted = mode == "accepted"
        crossed = mode == "crossed-prack"
        if applied:
            rseq = 2011 + side
            cseq, invite, early = fixture["send_hold_with_reliable_answer"](origin, peer, rseq)
            branch = early.fields["via"].partition(";branch=")[2].split(";", 1)[0]
            prack_in = f"{early.fields['rseq']} {cseq} INVITE"
            prack_out = f"{rseq} {invite.fields['cseq']}"
            if not crossed:
                assert rack.exchange_prack(origin, peer, prack_in, prack_out)["status"] == 200
        else:
            cseq, invite, branch = send_pending(origin, peer)
        if premature_ack:
            origin.send_request("ACK", cseq=cseq, branch=branch)
            assert not select.select([origin.sip, peer.sip], [], [], .2)[0]
        call.sample("before-cancel")
        count = fixture["confirmations"]()
        cancel_pending(origin, peer, cseq, invite, branch)
        peer.send_reply(invite, "200 OK" if accepted else "487 Request Terminated")
        if not accepted:
            ack = sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"),
                             call_id=peer.call_id)
            assert ack.fields["via"] == invite.fields["via"]
        expected = 200 if applied else 487
        if crossed:
            assert not select.select([origin.sip], [], [], .15)[0]
            prack_cseq, _ = origin.send_request("PRACK", headers=(f"RAck: {prack_in}",))
            forwarded = sip.expect(peer.sip, "PRACK", call_id=peer.call_id)
            assert forwarded.fields["rack"] == prack_out
        final = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=expected,
                           call_id=origin.call_id)
        if crossed:
            peer.send_reply(forwarded, "200 OK")
            sip.expect(origin.sip, "SIP/2.0", cseq=f"{prack_cseq} PRACK", status=200,
                       call_id=origin.call_id)
        assert not final.body
        if applied and not accepted:
            fixture["before_ack"](origin, peer, cseq)
        origin.send_request("ACK", cseq=cseq, branch=branch if expected >= 300 else None)
        recovery_cseqs = []
        if applied and not accepted:
            offers = fixture["receive_offers"](call)
            for leg in call.legs:
                fixture["reply_and_ack"](leg, offers[leg.side], True)
            fixture["wait_for_confirmation"](count)
            recovery_cseqs = [int(offers[leg.side].fields["cseq"].split()[0]) for leg in call.legs]
        if accepted:
            sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"),
                       call_id=peer.call_id)
        call.sample("after-final")
        assert call.received["after-final"] == (call.received["before-cancel"] if accepted
                                               else [sip.WIDTH, sip.WIDTH])
        call.finish()
        print(json.dumps({"side": side, "mode": mode, "call_ids": [leg.call_id for leg in call.legs],
                          "addresses": [leg.address for leg in call.legs], "cseq": cseq,
                          "peer_cseq": int(invite.fields["cseq"].split()[0]), "final": expected,
                          "recovery_cseqs": recovery_cseqs, "rtp": call.received, "sessions_remaining": 0}),
              flush=True)


def audit(directory):
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(rows) == 11
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    sbc = sip.SBC[0]
    report = []
    for row in rows:
        side = row["side"]
        origin, peer = row["addresses"][side], row["addresses"][1 - side]
        origin_id, peer_id = row["call_ids"][side], row["call_ids"][1 - side]

        def matching(src, dst, key, seq, method, status):
            return [f["frame"] for f in frames if (f["source"], f["dest"], f["call_id"],
                    f["cseq"], f["method"], f["status"]) == (src, dst, key, seq, method, status)]

        cancel_inside, = matching(origin, sbc, origin_id, row["cseq"], "CANCEL", None)
        cancel_outside, = matching(sbc, peer, peer_id, row["peer_cseq"], "CANCEL", None)
        cancel_ok, = matching(sbc, origin, origin_id, row["cseq"], "CANCEL", 200)
        assert cancel_inside < cancel_ok and cancel_inside < cancel_outside
        invited = matching(sbc, origin, origin_id, row["cseq"], "INVITE", row["final"])[0]
        assert not matching(sbc, origin, origin_id, row["cseq"], "INVITE",
                            487 if row["final"] == 200 else 200)
        acknowledgments = matching(origin, sbc, origin_id, row["cseq"], "ACK", None)
        if row["mode"] == "premature-ack":
            early_ack, receipt = acknowledgments
            assert early_ack < cancel_inside
        else:
            receipt, = acknowledgments
        assert cancel_ok < invited < receipt
        peer_final, = matching(peer, sbc, peer_id, row["peer_cseq"], "INVITE",
                               200 if row["mode"] == "accepted" else 487)
        peer_ack, = matching(sbc, peer, peer_id, row["peer_cseq"], "ACK", None)
        assert peer_final < peer_ack
        if row["mode"] != "accepted":
            assert peer_ack < invited
        recovery = [next(iter(matching(sbc, addr, key, seq, "INVITE", None)))
                    for addr, key, seq in zip(row["addresses"], row["call_ids"], row["recovery_cseqs"])]
        assert all(receipt < event for event in recovery)
        if row["mode"] == "crossed-prack":
            prack, = [f["frame"] for f in frames if f["source"] == origin and f["dest"] == sbc and
                      f["call_id"] == origin_id and f["method"] == "PRACK"]
            assert peer_ack < prack < invited
        report.append({"side": side, "mode": row["mode"], "cancel": cancel_inside,
                       "final": invited, "origin_ack": receipt, "recovery": recovery})
    print(json.dumps(report))


def complete_invite(origin, peer, cseq, invite):
    peer.send_reply(invite, "200 OK", body=peer.sdp("recvonly"))
    sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=200, call_id=origin.call_id)
    origin.send_request("ACK", cseq=cseq)
    sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)


def late_cancel(origin, peer, cseq, branch, expected):
    origin.send_request("CANCEL", cseq=cseq, branch=branch)
    response = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} CANCEL", call_id=origin.call_id)
    assert response.status == expected, response
    assert not select.select([peer.sip], [], [], .2)[0]


def probe_late(side, mode):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + 10 * side
        old, pending, old_branch = send_pending(origin, peer)
        complete_invite(origin, peer, old, pending)
        if mode == "replayed-after-invite":
            time.sleep(3)
            late_cancel(origin, peer, old, old_branch, 200)
            time.sleep(3)
        current, incoming, _ = send_pending(origin, peer)
        assert current != old
        late_cancel(origin, peer, old, old_branch, 200)
        if mode == "replayed-after-invite":
            late_cancel(origin, peer, old, None, 481)
        complete_invite(origin, peer, current, incoming)
        call.finish()
        print(json.dumps({"side": side, "mode": mode, "call_ids": [leg.call_id for leg in call.legs],
                          "old": old, "current": current, "sessions_remaining": 0}), flush=True)


def audit_late(directory):
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    rows = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(rows) == 4
    for row in rows:
        side = row["side"]
        original, recipient = row["call_ids"][side], row["call_ids"][1 - side]
        current, = [f["frame"] for f in frames if f["method"] == "INVITE" and f["status"] is None
                    and f["call_id"] == original and f["cseq"] == row["current"]]
        replies = [f["status"] for f in frames if f["method"] == "CANCEL" and f["call_id"] == original
                   and f["status"] is not None and f["cseq"] == row["old"] and f["frame"] > current]
        assert replies == ([200] if row["mode"] == "fresh" else [200, 481]), replies
        assert not any(f["call_id"] == recipient and f["method"] == "CANCEL" for f in frames)
    print(json.dumps({"verified": len(rows), "late_cancel_forwarded": 0}))


if __name__ == "__main__":
    late_mode = os.environ.get("LUMINOR_REINVITE_RECOVERY_CANCEL_LATE") == "1"
    if len(sys.argv) > 1:
        (audit_late if late_mode else audit)(Path(sys.argv[2]))
    elif late_mode:
        for mode in ("fresh", "replayed-after-invite"):
            for side in (0, 1):
                probe_late(side, mode)
    else:
        initial_control()
        for mode in ("before-media", "premature-ack", "after-media", "crossed-prack", "accepted"):
            for side in (0, 1):
                probe(side, mode)
