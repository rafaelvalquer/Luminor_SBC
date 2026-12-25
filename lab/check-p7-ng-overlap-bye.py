"""Exercise BYE while a local B2B re-INVITE is waiting on its peer."""
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import select
import time


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
with ExitStack() as stack:
    call = sip["Call"](stack)
    call.setup()
    origin, peer = call.legs
    seq, branch = origin.send_request("INVITE", body=origin.sdp("sendrecv"))
    invite = sip["forwarded_invite"](origin, peer, peer.call_id)
    remote_seq = invite.fields["cseq"].split()[0]
    peer.send_reply(invite, "180 Ringing")
    sip["expect"](origin.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=180)
    call.sample("pending")
    assert call.received["pending"] == [sip["WIDTH"]] * 2
    bye_seq, _ = origin.send_request("BYE")
    started = time.monotonic()
    events = set()
    required = {"cancel", "peer-ack", "invite-final", "peer-bye", "bye-ok"}
    while events != required:
        assert time.monotonic() - started < 15, events
        for channel in select.select([origin.sip, peer.sip], [], [], .1)[0]:
            message = sip["Message"].receive(channel, 0)
            cseq = message.fields["cseq"]
            if channel is origin.sip:
                assert message.fields["call-id"] == origin.call_id
                if message.status == 487 and cseq == f"{seq} INVITE":
                    origin.send_request("ACK", cseq=seq, branch=branch)
                    events.add("invite-final")
                elif message.status == 200 and cseq == f"{bye_seq} BYE":
                    events.add("bye-ok")
                else:
                    assert message.status and 100 <= message.status < 200, message.start
            else:
                assert message.fields["call-id"] == peer.call_id
                if message.method == "CANCEL":
                    assert cseq == f"{remote_seq} CANCEL" and message.fields["via"] == invite.fields["via"]
                    peer.send_reply(message, "200 OK")
                    peer.send_reply(invite, "487 Request Terminated")
                    events.add("cancel")
                elif message.method == "ACK":
                    assert cseq == f"{remote_seq} ACK" and "cancel" in events
                    events.add("peer-ack")
                elif message.method == "BYE":
                    assert "peer-ack" in events and int(cseq.split()[0]) > int(remote_seq)
                    peer.send_reply(message, "200 OK")
                    events.add("peer-bye")
                else:
                    raise AssertionError(message.start)
    assert set(sip["request"]("list")["calls"]) == set(call.session_ids)
    retired = time.monotonic()
    while sip["request"]("list")["calls"]:
        assert time.monotonic() - retired < 40
        time.sleep(.25)
    assert time.monotonic() - retired >= 25
print(json.dumps({"events": sorted(events), "terminal_retention": "verified", "remaining_sessions": 0}))
