"""Verify PRACK response ordering and RAck lifetime across re-INVITEs."""

import argparse
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import sys


path = Path(__file__).with_name("check-p2-deferred-reinvite-sip-rack.py")
spec = importlib.util.spec_from_file_location("rack_fixture", path)
rack = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = rack
spec.loader.exec_module(rack)
sip = rack.sip


def invite_sequences(pending):
    return [pending[0], int(pending[2].fields["cseq"].split()[0])]


def two_provisionals(origin, peer):
    rseq = 1101
    pending = rack.begin_invite(origin, peer, rseq)
    invite_cseq, _, invite, origin_rack, peer_rack = pending
    prack_cseq, _ = origin.send_request("PRACK", headers=(f"RAck: {origin_rack}",))
    first_prack = sip.expect(peer.sip, "PRACK", call_id=peer.call_id)
    assert first_prack.fields.get("rack") == peer_rack, first_prack.fields

    # The peer has received PRACK 1 and holds its final until PRACK 2 is answered.
    peer.send_reply(invite, "183 Session Progress", headers=("Require: 100rel", f"RSeq: {rseq + 1}"))
    early = sip.expect(origin.sip, "SIP/2.0", cseq=f"{invite_cseq} INVITE", status=183, call_id=origin.call_id)
    origin_rseq = int(early.fields["rseq"])
    assert origin_rseq == int(origin_rack.split()[0]) + 1, early.fields
    next_rack = f"{origin_rseq} {invite_cseq} INVITE"
    expected = f"{rseq + 1} {invite.fields['cseq']}"
    second = rack.exchange_prack(origin, peer, next_rack, expected)

    peer.send_reply(first_prack, "200 OK")
    first_reply = sip.expect(origin.sip, "SIP/2.0", cseq=f"{prack_cseq} PRACK", status=200, call_id=origin.call_id)
    first = {"cseq": prack_cseq, "sent_rack": origin_rack, "expected_rack": peer_rack,
             "forwarded_racks": [first_prack.fields["rack"]], "status": first_reply.status}
    requests = {"first": first, "second-while-first-pending": second}
    if second["status"] != 200:
        requests["second-retry"] = rack.exchange_prack(origin, peer, next_rack, expected)
    rack.reject_invite(origin, peer, pending)
    return {"case": "two-reliable-provisionals", "invite_cseqs": [invite_sequences(pending)], "prack": requests}


def two_invites(origin, peer):
    first = rack.begin_invite(origin, peer, 1201)
    rack.reject_invite(origin, peer, first)
    second = rack.begin_invite(origin, peer, 1201)
    previous = rack.exchange_prack(origin, peer, first[3], first[4])
    current = rack.exchange_prack(origin, peer, second[3], second[4])
    rack.reject_invite(origin, peer, second)
    return {"case": "previous-invite-still-owes-prack", "invite_cseqs": [invite_sequences(first), invite_sequences(second)],
            "prack": {"previous": previous, "current": current}}


def probe(scenario, side):
    with ExitStack() as stack:
        call = sip.Call(stack)
        call.setup()
        call.sample("original")
        origin, peer = call.legs[side], call.legs[1 - side]
        origin.cseq = 40 + side * 10
        report = scenario(origin, peer)
        call.sample("after-rejection")
        assert all(value == [sip.WIDTH, sip.WIDTH] for value in call.received.values()), call.received
        call.finish()
        report.update(offerer=("caller", "callee")[side], sides=[origin.address, peer.address],
                      sip_call_ids=[origin.call_id, peer.call_id], rtp=call.received,
                      rtcp_bidirectional=True, sessions_remaining=0)
        print(json.dumps(report), flush=True)
        return report


def audit_capture(directory):
    frames = list(rack.read_sip_frames(directory / "signaling-wire.tsv"))
    reports = [json.loads(line) for line in (directory / "endpoints.jsonl").read_text().splitlines()]
    assert len(reports) == 4, reports
    sbc = sip.SBC[0]
    summaries = []
    for report in reports:
        origin, peer = report["sides"]
        origin_id, peer_id = report["sip_call_ids"]

        def matching(source, dest, method, status, call_id, cseq=None):
            return [event for event in frames if (event["source"], event["dest"], event["method"],
                                                   event["status"], event["call_id"]) ==
                    (source, dest, method, status, call_id) and (cseq is None or event["cseq"] == cseq)]

        early = []
        finals = []
        for upstream, downstream in report["invite_cseqs"]:
            received, = matching(peer, sbc, "INVITE", 488, peer_id, downstream)
            delivered, = matching(sbc, origin, "INVITE", 488, origin_id, upstream)
            assert received["frame"] < delivered["frame"]
            finals.append(delivered["frame"])
            early.append([event["frame"] for event in matching(sbc, origin, "INVITE", 183, origin_id, upstream)])
        incoming = matching(origin, sbc, "PRACK", None, origin_id)
        outgoing = matching(sbc, peer, "PRACK", None, peer_id)
        records = {}
        assert len(incoming) == len(report["prack"]), report
        assert len(outgoing) == sum(len(item["forwarded_racks"]) for item in report["prack"].values()), report
        for name, expected in report["prack"].items():
            sent, = [event for event in incoming if event["cseq"] == expected["cseq"]]
            assert sent["rack"] == expected["sent_rack"], sent
            delivered, = matching(sbc, origin, "PRACK", expected["status"], origin_id, sent["cseq"])
            forwarded = [event for event in outgoing if sent["frame"] < event["frame"] < delivered["frame"]
                         and event["rack"] == expected["expected_rack"]]
            assert [event["rack"] for event in forwarded] == expected["forwarded_racks"], (name, forwarded)
            peer_finals = []
            for outbound in forwarded:
                peer_final, = matching(peer, sbc, "PRACK", expected["status"], peer_id, outbound["cseq"])
                assert outbound["frame"] < peer_final["frame"] < delivered["frame"]
                peer_finals.append(peer_final["frame"])
            assert sent["frame"] < delivered["frame"]
            records[name] = {"request_frame": sent["frame"], "response_frame": delivered["frame"],
                             "outbound_frames": [event["frame"] for event in forwarded],
                             "peer_response_frames": peer_finals}

        if report["case"] == "two-reliable-provisionals":
            first, second = (records[name] for name in ("first", "second-while-first-pending"))
            first_183, second_183 = early[0]
            assert first_183 < first["request_frame"] < first["outbound_frames"][0] < second_183
            assert second_183 < second["request_frame"] < second["response_frame"] < first["peer_response_frames"][0]
            assert first["response_frame"] < finals[0]
            if "second-retry" in records:
                assert first["response_frame"] < records["second-retry"]["request_frame"] < finals[0]
        else:
            previous_183, = early[0]
            current_183, = early[1]
            assert previous_183 < finals[0] < current_183 < records["previous"]["request_frame"]
            assert records["previous"]["response_frame"] < records["current"]["request_frame"] < finals[1]
        assert all(event["frame"] > finals[-1] for event in frames
                   if event["method"] == "BYE" and event["call_id"] in (origin_id, peer_id))
        summaries.append({"scenario": report["case"], "offerer": report["offerer"], "prack": records,
                          "invite_488_frames": finals})
    print(json.dumps({"calls": summaries}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-wire", type=Path)
    args = parser.parse_args()
    if args.check_wire:
        audit_capture(args.check_wire)
    else:
        if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
            raise SystemExit("Run the SIP probe in an isolated network namespace")
        reports = [probe(scenario, side) for scenario in (two_provisionals, two_invites) for side in (0, 1)]
        failures = [(report["case"], report["offerer"], name, result)
                    for report in reports for name, result in report["prack"].items()
                    if result["status"] != 200 or result["forwarded_racks"] != [result["expected_rack"]]]
        assert not failures, failures
