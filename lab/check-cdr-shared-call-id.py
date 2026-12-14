"""Valida chamadas B2BUA com Call-ID e CSeq iguais em trunks distintos."""

from collections import defaultdict
from contextlib import ExitStack
import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import sys

LAB = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("cdr_sip_dialog", LAB / "check-p2-deferred-reinvite-sip.py")
sip = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sip)


def establish(caller, callee):
    seq, _ = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    invite = sip.forwarded_invite(caller, callee)
    callee.call_id = invite.fields["call-id"]
    assert callee.call_id != caller.call_id
    callee.origin = invite.fields["to"] + ";tag=" + callee.local_tag
    callee.destination = invite.fields["from"]
    callee.uri = sip.contact(invite.fields)
    callee.send_reply(invite, "200 OK", body=callee.sdp("sendrecv"))
    answer = sip.expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=200, call_id=caller.call_id)
    caller.destination = answer.fields["to"]
    caller.uri = sip.contact(answer.fields)
    caller.send_request("ACK", cseq=seq)
    sip.expect(callee.sip, "ACK", call_id=callee.call_id, cseq=invite.fields["cseq"].replace("INVITE", "ACK"))


def exercise(receiver, directions):
    calls = []
    with ExitStack() as stack:
        for i, (source, target) in enumerate((("127.0.0.10", "127.0.0.30"), ("127.0.0.11", "127.0.0.31"))):
            sip.ENDPOINTS = source, target
            caller, callee = [sip.Leg(stack, side) for side in range(2)]
            caller.call_id = "cdr-shared@lab.invalid"
            caller.uri = f"sip:{7000 + i}@127.0.0.20:5060"
            caller.destination = f"<{caller.uri}>"
            establish(caller, callee)
            calls.append((caller, callee))

        # Hold both 200s until both outgoing BYEs are in flight, then deliver
        # responses in reverse order. On reverse calls both ingress dialogs
        # carry exactly the same Call-ID, method and sequence.
        pending = []
        for (caller, callee), reverse in zip(calls, directions, strict=True):
            origin, peer = (callee, caller) if reverse else (caller, callee)
            seq, _ = origin.send_request("BYE", cseq=2)
            outbound = sip.expect(peer.sip, "BYE", call_id=peer.call_id)
            pending.append((origin, peer, outbound, seq))
        if all(directions):
            assert pending[0][2].fields["cseq"] == pending[1][2].fields["cseq"]
            assert pending[0][2].fields["to"] != pending[1][2].fields["to"]
        for origin, peer, outbound, seq in reversed(pending):
            peer.send_reply(outbound, "200 OK")
            sip.expect(origin.sip, "SIP/2.0", cseq=f"{seq} BYE", status=200, call_id=origin.call_id)

    calls_by_id = defaultdict(list)
    origin_digest = hashlib.sha256(b"cdr-shared@lab.invalid").hexdigest()
    for _ in range(6):
        event = json.loads(receiver.recv(4096))["params"]
        assert event["origin"] == origin_digest
        calls_by_id[event["call"]].append((event["sequence"], event["kind"], event["status"]))
    expected = [(1, "cdr.started", 0), (2, "cdr.answered", 200), (3, "cdr.ended", 200)]
    assert len(calls_by_id) == 2 and all(events == expected for events in calls_by_id.values())
    assert sip.request("list")["calls"] == []
    return set(calls_by_id)


if __name__ == "__main__":
    # Standalone fixture for the offline loopback network only. The test owns
    # its receiver and runs after the engine starts with the matching socket.
    sip.SBC = ("127.0.0.20", 5060)
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
        receiver.settimeout(3)
        receiver.bind(sys.argv[1])
        reverse = exercise(receiver, (True, True))
        mixed = exercise(receiver, (False, True))
        assert reverse.isdisjoint(mixed)
        print("PASS 4 chamadas, ambas as origens de BYE, 12 marcos correlacionados, 0 sessoes RTP residuais")
