"""Exercise stateless no-route replies and authorization controls in the SIP lab."""

from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import secrets
import select
import socket
import time

from rtpengine_ng import request
from sip_cancel import SBC, invite, wire


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))


def wait_invite_reply(caller, call_id, status):
    return sip["expect"](caller, "SIP/2.0", cseq="1 INVITE", status=status, call_id=call_id.split(": ", 1)[1])


with ExitStack() as stack:
    caller, outsider, primary, alternate = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
                                           for _ in range(4)]
    for channel, address in zip((caller, outsider, primary, alternate), (10, 41, 30, 31), strict=True):
        channel.bind((f"192.168.56.{address}", 5060))
    for channel in (caller, outsider):
        channel.connect(SBC)
    original, headers, uri, call_id = invite("7099", "192.168.56.10")
    alternate_via = headers[0].split(";branch=", 1)[0] + ";branch=z9hG4bK" + secrets.token_hex(16) + ";rport"
    for via in (headers[0], alternate_via):
        packet = original.replace(headers[0].encode(), via.encode(), 1)
        for _ in range(2):
            caller.send(packet)
            reply = wait_invite_reply(caller, call_id, 404)
            assert reply.start == "SIP/2.0 404 Unknown Trunk Destination"
            time.sleep(.05)
        caller.send(wire([f"ACK {uri} SIP/2.0", via, *headers[1:], "To: " + reply.fields["to"], "CSeq: 1 ACK"]))
    packet, _, uri, call_id = invite("7099", "192.168.56.10")
    caller.send(packet.replace(uri.encode(), uri.replace("192.168.56.20", "192.168.56.99").encode()))
    wait_invite_reply(caller, call_id, 404)
    packet, _, _, call_id = invite("7099", "192.168.56.41")
    outsider.send(packet)
    wait_invite_reply(outsider, call_id, 403)
    assert not select.select([primary, alternate], [], [], .25)[0], "unmatched INVITE leaked to egress"
    assert not request("list")["calls"]

print(json.dumps({"unmatched_transactions": 2, "unmatched_404": 4, "wrong_domain": 404,
                  "unauthorized_ingress": 403, "outgoing_invites": 0, "remaining_rtp_sessions": 0}))
