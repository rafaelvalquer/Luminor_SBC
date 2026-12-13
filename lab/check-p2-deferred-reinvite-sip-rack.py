"""Verify RAck translation and PRACK lifetime in established SIP dialogs."""

import argparse
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path
import select
import sys
import time

from sip_cancel import reply_fields


def load_fixture():
    path = Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")
    spec = importlib.util.spec_from_file_location("deferred_reinvite_sip", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


sip = load_fixture()


def begin_invite(origin, peer, rseq):
    cseq, branch = origin.send_request("INVITE", body=origin.sdp("sendonly"), headers=("Supported: 100rel",))
    invite = sip.forwarded_invite(origin, peer, call_id=peer.call_id)
    downstream_cseq, method = invite.fields["cseq"].split()
    assert method == "INVITE" and int(downstream_cseq) != cseq, (cseq, invite.fields["cseq"])
    assert sip.validate_sdp(invite.body, "sendonly") == peer.relay_port, invite.body
    assert "100rel" in invite.fields["supported"], invite.fields
    peer.send_reply(invite, "183 Session Progress", body=peer.sdp("recvonly"),
                    headers=("Require: 100rel", f"RSeq: {rseq}"))
    early = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=183, call_id=origin.call_id)
    assert "100rel" in early.fields["require"], early.fields
    upstream = f"{int(early.fields['rseq'])} {cseq} INVITE"
    downstream = f"{rseq} {downstream_cseq} INVITE"
    return cseq, branch, invite, upstream, downstream


def reject_invite(origin, peer, pending):
    cseq, branch, invite, _, _ = pending
    peer.send_reply(invite, "488 Not Acceptable Here")
    response = sip.expect(origin.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=488, call_id=origin.call_id)
    assert not response.body
    origin.send_request("ACK", cseq=cseq, branch=branch)
    ack = sip.expect(peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=peer.call_id)
    assert ack.fields["via"] == invite.fields["via"]


def exchange_prack(origin, peer, request_rack, expected_rack):
    cseq, _ = origin.send_request("PRACK", headers=(f"RAck: {request_rack}",))
    forwarded = []
    deadline = time.monotonic() + 4
    while True:
        ready, _, _ = select.select([origin.sip, peer.sip], [], [], max(0, deadline - time.monotonic()))
        assert ready, f"no response to PRACK with RAck {request_rack!r}"
        if peer.sip in ready:
            request = sip.expect(peer.sip, "PRACK", call_id=peer.call_id)
            observed = request.fields.get("rack")
            accepted = expected_rack is not None and observed == expected_rack
            peer.send_reply(request, "200 OK" if accepted else "481 Call/Transaction Does Not Exist")
            forwarded.append(observed)
        if origin.sip in ready:
            response = sip.Message.receive(origin.sip, 0)
            if response.status is not None and response.status < 200:
                continue
            assert response.fields.get("cseq") == f"{cseq} PRACK", response
            assert response.fields.get("call-id") == origin.call_id, response
            return {"cseq": cseq, "sent_rack": request_rack, "forwarded_racks": forwarded,
                    "status": response.status, "expected_rack": expected_rack}


def verify_endpoints(side):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        call.sample("original")
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10

        first = begin_invite(origin, peer, 971 + side)
        rseq, cseq, _ = first[3].split()
        downstream_cseq = first[4].split()[1]
        requests = {
            "wrong-rseq": exchange_prack(origin, peer, f"{int(rseq) + 13} {cseq} INVITE", None),
            "wrong-cseq": exchange_prack(origin, peer, f"{rseq} {downstream_cseq} INVITE", None),
            "wrong-method": exchange_prack(origin, peer, f"{rseq} {cseq} UPDATE", None),
            "matching": exchange_prack(origin, peer, first[3], first[4]),
            "already-acknowledged": exchange_prack(origin, peer, first[3], None),
        }
        assert requests["matching"]["cseq"] != requests["already-acknowledged"]["cseq"]
        call.sample("pending-after-prack")
        reject_invite(origin, peer, first)
        call.sample("after-first-488")

        second = begin_invite(origin, peer, 1191 + side)
        reject_invite(origin, peer, second)
        # RFC 3262 §3 keeps the matching PRACK due after a non-2xx final.
        requests["late-matching"] = exchange_prack(origin, peer, second[3], second[4])
        call.sample("after-late-prack")
        call.finish()

        report = {"offerer": ("caller", "callee")[side], "sides": [origin.address, peer.address],
                  "sip_call_ids": [origin.call_id, peer.call_id],
                  "invite_cseqs": [[pending[0], int(pending[2].fields["cseq"].split()[0])]
                                   for pending in (first, second)],
                  "prack": requests, "rtp": call.received, "rtcp_bidirectional": True, "sessions_remaining": 0}
        print(json.dumps(report), flush=True)
        assert all(value == [sip.WIDTH, sip.WIDTH] for value in call.received.values()), report
        for name, transaction in requests.items():
            expected_rack = transaction["expected_rack"]
            assert transaction["status"] == (200 if expected_rack else 481), (name, transaction)
            assert transaction["forwarded_racks"] == ([expected_rack] if expected_rack else []), (name, transaction)


def read_sip_frames(path):
    for row in path.read_text().splitlines():
        frame, source, dest, sport, dport, payload = row.split("\t")
        if "5060" not in (sport, dport):
            continue
        packet = bytes.fromhex(payload)
        fields = {key: line.split(":", 1)[1].strip() for key, line in reply_fields(packet).items()}
        seq, method = fields["cseq"].split()
        status = int(packet.split(b" ", 2)[1]) if packet.startswith(b"SIP/2.0 ") else None
        yield {"frame": int(frame), "source": source, "dest": dest, "call_id": fields["call-id"],
               "cseq": int(seq), "method": method, "status": status, "rack": fields.get("rack")}


def verify_capture(directory):
    frames = list(read_sip_frames(directory / "signaling-wire.tsv"))
    reports = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(reports) == 2, reports
    sbc = sip.SBC[0]
    summaries = []
    for report in reports:
        origin, peer = report["sides"]
        origin_id, peer_id = report["sip_call_ids"]

        def matching(source, dest, method, status, call_id, cseq=None):
            return [event for event in frames if (event["source"], event["dest"], event["method"],
                                                   event["status"], event["call_id"]) ==
                    (source, dest, method, status, call_id) and (cseq is None or event["cseq"] == cseq)]

        finals = []
        for upstream, downstream in report["invite_cseqs"]:
            received, = matching(peer, sbc, "INVITE", 488, peer_id, downstream)
            delivered, = matching(sbc, origin, "INVITE", 488, origin_id, upstream)
            assert received["frame"] < delivered["frame"]
            finals.append(delivered["frame"])
        outgoing = matching(sbc, peer, "PRACK", None, peer_id)
        incoming = matching(origin, sbc, "PRACK", None, origin_id)
        assert len(incoming) == len(report["prack"]) and len(outgoing) == 2, report
        records = {}
        for name, expected in report["prack"].items():
            sent, = [event for event in incoming if event["cseq"] == expected["cseq"]]
            assert sent["rack"] == expected["sent_rack"], sent
            final_prack, = matching(sbc, origin, "PRACK", expected["status"], origin_id, sent["cseq"])
            assert sent["frame"] < final_prack["frame"]
            forwarded = [event for event in outgoing if sent["frame"] < event["frame"] < final_prack["frame"]]
            assert [event["rack"] for event in forwarded] == expected["forwarded_racks"], (name, forwarded)
            for outbound in forwarded:
                peer_final, = matching(peer, sbc, "PRACK", 200, peer_id, outbound["cseq"])
                assert outbound["frame"] < peer_final["frame"] < final_prack["frame"]
            records[name] = [sent["frame"], final_prack["frame"]]
        assert records["matching"][1] < records["already-acknowledged"][0] < finals[0]
        assert finals[1] < records["late-matching"][0]
        assert all(event["frame"] > records["late-matching"][1] for event in frames
                   if event["method"] == "BYE" and event["call_id"] in (origin_id, peer_id))
        summaries.append({"offerer": report["offerer"], "invite_488_frames": finals,
                          "prack_frames": records, "pracks_forwarded": len(outgoing)})
    print(json.dumps({"calls": summaries}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-wire", type=Path)
    args = parser.parse_args()
    if args.check_wire:
        verify_capture(args.check_wire)
    else:
        for side in (0, 1):
            verify_endpoints(side)
