"""Verify anchored reliable early media and a bodyless final throughout a re-INVITE."""

import argparse
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import select
import sys
import time

from rtpengine_ng import request


path = Path(__file__).with_name("check-p2-deferred-reinvite-sip-rack.py")
spec = importlib.util.spec_from_file_location("reliable_prack_fixture", path)
rack = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rack
spec.loader.exec_module(rack)
sip = rack.sip


def finish_rejected(call):
    """Close both dialogs when the relay rejects a 200 already accepted by the peer."""
    channels = {leg.sip: leg for leg in call.legs}
    ready, _, _ = select.select(list(channels), [], [], .5)
    if not ready:
        call.finish()
        return False
    deadline = time.monotonic() + 4
    while channels:
        ready, _, _ = select.select(list(channels), [], [], max(0, deadline - time.monotonic()))
        assert ready, "only one B2B dialog was terminated"
        for channel in ready:
            leg = channels[channel]
            bye = sip.expect(channel, "BYE", call_id=leg.call_id)
            leg.send_reply(bye, "200 OK")
            del channels[channel]
    deadline = time.monotonic() + 2
    while request("list")["calls"] and time.monotonic() < deadline:
        time.sleep(.05)
    assert request("list")["calls"] == [], "RTPengine retained a session after automatic BYE"
    return True


def crossed_invite_final(origin, peer, cseq, invite, early, peer_rseq):
    peer.send_reply(invite, "200 OK")
    sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
    quiet_until = time.monotonic() + .15
    while select.select([origin.sip], [], [], max(0, quiet_until - time.monotonic()))[0]:
        message = sip.Message.receive(origin.sip, 0)
        assert message.status == 183 and message.body == early.body, message
        assert message.fields["cseq"] == f"{cseq} INVITE" and message.fields["rseq"] == early.fields["rseq"]

    upstream = f"{int(early.fields['rseq'])} {cseq} INVITE"
    downstream = f"{peer_rseq} {invite.fields['cseq']}"
    prack_cseq, _ = origin.send_request("PRACK", headers=(f"RAck: {upstream}",))
    delivered = sip.expect(peer.sip, "PRACK", call_id=peer.call_id)
    assert delivered.fields.get("rack") == downstream, delivered
    peer.send_reply(delivered, "200 OK")
    replies = {}
    deadline = time.monotonic() + 4
    while len(replies) < 2:
        message = sip.Message.receive(origin.sip, max(0, deadline - time.monotonic()))
        assert message.fields["call-id"] == origin.call_id and message.status is not None, message
        if message.status < 200:
            continue
        assert message.fields["cseq"] in (f"{cseq} INVITE", f"{prack_cseq} PRACK"), message
        replies[message.fields["cseq"]] = message
    final = replies[f"{cseq} INVITE"]
    prack = {"cseq": prack_cseq, "sent_rack": upstream, "expected_rack": downstream,
             "forwarded_racks": [delivered.fields["rack"]], "status": replies[f"{prack_cseq} PRACK"].status}
    return prack, final


def probe(side, early_final=False, codec="PCMA"):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup(codec)
        call.sample("established")
        origin, peer = call.legs[side], call.legs[1 - side]
        cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendonly", codec=codec),
                                          headers=("Supported: 100rel",))
        invite = sip.forwarded_invite(origin, peer, call_id=peer.call_id)
        assert sip.validate_sdp(invite.body, "sendonly", call.payload_type) == peer.relay_port, invite.body
        call.sample("before-183")

        peer_rseq = 1801 + side
        peer.send_reply(invite, "183 Session Progress", body=peer.sdp("recvonly", codec=codec),
                        headers=("Require: 100rel", f"RSeq: {peer_rseq}"))
        early = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=183, call_id=origin.call_id)
        assert "100rel" in early.fields["require"], early.fields
        anchored = bool(early.body) and sip.validate_sdp(early.body, "recvonly", call.payload_type) == origin.relay_port
        call.sample("after-183")
        if early_final:
            prack, final = crossed_invite_final(origin, peer, cseq, invite, early, peer_rseq)
        else:
            prack = rack.exchange_prack(origin, peer, f"{int(early.fields['rseq'])} {cseq} INVITE",
                                        f"{peer_rseq} {invite.fields['cseq']}")
            call.sample("after-prack-before-final")
            peer.send_reply(invite, "200 OK")
            final = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", call_id=origin.call_id)
        assert final.status is not None and final.status >= 200, final.start
        origin.send_request("ACK", cseq=cseq, branch=branch if final.status >= 300 else None)
        if not early_final:
            sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
        automatic_byes = False
        if final.status == 200:
            call.sample("after-final")
            call.finish()
        else:
            automatic_byes = finish_rejected(call)

        return {"offerer": ("caller", "callee")[side], "codec": codec, "sides": [origin.address, peer.address],
                "sip_call_ids": [origin.call_id, peer.call_id], "invite_cseqs": [cseq, int(invite.fields["cseq"].split()[0])],
                "anchored_183": anchored, "early_final": early_final, "relay_ports": [origin.relay_port, peer.relay_port],
                "prack": prack, "invite_status": final.status, "final_has_sdp": bool(final.body),
                "automatic_byes": automatic_byes, "rtp": call.received, "rtcp_bidirectional": True,
                "sessions_remaining": 0}


def assert_reliable_media(reports):
    failures = []
    for side, report in enumerate(reports):
        both = [sip.WIDTH, sip.WIDTH]
        negotiated = [0, sip.WIDTH] if side == 0 else [sip.WIDTH, 0]
        expected = {"established": both, "before-183": both, "after-183": negotiated,
                    "after-prack-before-final": negotiated, "after-final": negotiated}
        if report.get("early_final"):
            del expected["after-prack-before-final"]
        prack = report["prack"]
        if (not report["anchored_183"] or prack["status"] != 200 or
                prack["forwarded_racks"] != [prack["expected_rack"]] or
                report["invite_status"] != 200 or report["final_has_sdp"] or report["automatic_byes"] or
                report["rtp"] != expected):
            failures.append({"offerer": report["offerer"], "anchored_183": report["anchored_183"],
                             "prack_status": prack["status"], "invite_status": report["invite_status"],
                             "final_has_sdp": report["final_has_sdp"], "rtp": report["rtp"], "expected": expected})
    assert not failures, failures


def audit_capture(directory):
    wire = directory / "signaling-wire.tsv"
    frames = list(rack.read_sip_frames(wire))
    bodies = {}
    for row in wire.read_text().splitlines():
        frame, _, _, sport, dport, payload = row.split("\t")
        if "5060" in (sport, dport):
            bodies[int(frame)] = bytes.fromhex(payload).decode("ascii").partition("\r\n\r\n")[2]

    reports = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(reports) == 2, reports
    sbc = sip.SBC[0]
    summaries = []
    for report in reports:
        origin, peer = report["sides"]
        origin_id, peer_id = report["sip_call_ids"]
        origin_cseq, peer_cseq = report["invite_cseqs"]

        def matching(source, dest, method, status, call_id, cseq=None):
            return [event for event in frames if (event["source"], event["dest"], event["method"],
                                                   event["status"], event["call_id"]) ==
                    (source, dest, method, status, call_id) and (cseq is None or event["cseq"] == cseq)]

        early_in, = matching(peer, sbc, "INVITE", 183, peer_id, peer_cseq)
        early_out, = matching(sbc, origin, "INVITE", 183, origin_id, origin_cseq)
        assert "a=recvonly" in bodies[early_in["frame"]].splitlines()
        origin_body = bodies[early_out["frame"]]
        if report["anchored_183"]:
            payload_type = {"PCMA": 8, "PCMU": 0}[report.get("codec", "PCMA")]
            assert sip.validate_sdp(origin_body, "recvonly", payload_type) == report["relay_ports"][0]
        else:
            assert not origin_body, origin_body

        prack = report["prack"]
        prack_in, = matching(origin, sbc, "PRACK", None, origin_id, prack["cseq"])
        prack_out, = matching(sbc, peer, "PRACK", None, peer_id)
        assert prack_in["rack"] == prack["sent_rack"] and [prack_out["rack"]] == prack["forwarded_racks"]
        prack_final_in, = matching(peer, sbc, "PRACK", prack["status"], peer_id, prack_out["cseq"])
        prack_final_out, = matching(sbc, origin, "PRACK", prack["status"], origin_id, prack["cseq"])
        final_in, = matching(peer, sbc, "INVITE", 200, peer_id, peer_cseq)
        final_out, = matching(sbc, origin, "INVITE", report["invite_status"], origin_id, origin_cseq)
        assert not bodies[final_in["frame"]]
        assert bool(bodies[final_out["frame"]]) == report["final_has_sdp"]
        if report.get("early_final"):
            ack, = matching(sbc, peer, "ACK", None, peer_id, peer_cseq)
            assert prack_out["frame"] < prack_final_in["frame"] < prack_final_out["frame"]
            order = [early_in, early_out, final_in, ack, prack_in, prack_out, final_out]
        else:
            order = [early_in, early_out, prack_in, prack_out, prack_final_in, prack_final_out, final_in, final_out]
        assert [event["frame"] for event in order] == sorted(event["frame"] for event in order)
        byes = [event for event in frames if event["method"] == "BYE" and event["status"] is None
                and event["call_id"] in (origin_id, peer_id)]
        assert len(byes) == 2 and all(event["frame"] > final_out["frame"] for event in byes), byes
        assert (len([event for event in byes if event["source"] == sbc]) == 2) == report["automatic_byes"]
        summaries.append({"offerer": report["offerer"], "frames": [event["frame"] for event in order],
                          "anchored_183": report["anchored_183"], "invite_status": report["invite_status"],
                          "automatic_byes": report["automatic_byes"]})
    print(json.dumps({"calls": summaries}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-wire", type=Path)
    parser.add_argument("--early-final", action="store_true")
    parser.add_argument("--codec", choices=("PCMA", "PCMU"), default="PCMA")
    args = parser.parse_args()
    if args.check_wire:
        audit_capture(args.check_wire)
    else:
        if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
            raise SystemExit("Run the SIP probe in an isolated network namespace")
        reports = []
        for side in (0, 1):
            report = probe(side, args.early_final, args.codec)
            print(json.dumps(report), flush=True)
            reports.append(report)
        assert_reliable_media(reports)
