"""Drive a rejected or retried CDR dialog using the existing SIP fixture."""
from contextlib import ExitStack
import json
import runpy
from pathlib import Path
import sys
import time

sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
leg = sip["Leg"]
expect = sip["expect"]

if sys.argv[1] == "bye-481":
    for index in (0, 1):
        with ExitStack() as stack:
            call = sip["Call"](stack)
            call.setup()
            sender, recipient = call.legs[index], call.legs[1 - index]
            sequence, _ = sender.send_request("BYE")
            bye = expect(recipient.sip, "BYE", call_id=recipient.call_id)
            recipient.send_reply(bye, "481 Call/Transaction Does Not Exist")
            expect(sender.sip, "SIP/2.0", cseq=f"{sequence} BYE", status=481, call_id=sender.call_id)
            for _ in range(20):
                if not sip["request"]("list")["calls"]:
                    break
                time.sleep(0.1)
            assert not sip["request"]("list")["calls"]
    print(json.dumps({"bye_responses": [481, 481], "remaining_rtp_sessions": 0}))
    sys.exit(0)

with ExitStack() as stack:
    caller, primary = [leg(stack, side) for side in range(2)]
    seq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    first = sip["forwarded_invite"](caller, primary)
    if sys.argv[1] == "no-200":
        primary.send_reply(first, "486 Busy Here")
        expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=486)
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=seq, branch=branch)
        print(json.dumps({"primary": 486, "final": 486}))
    else:
        leg.__init__.__globals__["ENDPOINTS"] = (caller.address, "192.168.56.31")
        alternate = leg(stack, 1)
        primary.send_reply(first, "503 Service Unavailable")
        expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        second = sip["forwarded_invite"](caller, alternate)
        if sys.argv[1] == "failover-exhausted":
            alternate.send_reply(second, "480 Temporarily Unavailable")
            expect(alternate.sip, "ACK", cseq=second.fields["cseq"].replace("INVITE", "ACK"))
            response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=480)
            caller.destination = response.fields["to"]
            caller.send_request("ACK", cseq=seq, branch=branch)
            print(json.dumps({"primary": 503, "alternate": 480, "final": 480}))
            sys.exit(0)
        alternate.call_id = second.fields["call-id"]
        alternate.origin = second.fields["to"] + ";tag=" + alternate.local_tag
        alternate.destination = second.fields["from"]
        alternate.uri = sip["contact"](second.fields)
        alternate.send_reply(second, "200 OK", body=alternate.sdp("sendrecv"))
        answer = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=200)
        caller.destination = answer.fields["to"]
        caller.uri = sip["contact"](answer.fields)
        caller.send_request("ACK", cseq=seq)
        expect(alternate.sip, "ACK", cseq=second.fields["cseq"].replace("INVITE", "ACK"))
        bye_seq, _ = caller.send_request("BYE")
        bye = expect(alternate.sip, "BYE", call_id=alternate.call_id)
        alternate.send_reply(bye, "200 OK")
        expect(caller.sip, "SIP/2.0", cseq=f"{bye_seq} BYE", status=200)
        print(json.dumps({"primary": 503, "alternate": 200, "bye": 200}))
