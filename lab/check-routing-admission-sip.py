"""Exercise a real quota refusal and retransmission before egress."""

from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import select

from sip_cancel import invite, wire


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
with ExitStack() as stack:
    active = sip["Call"](stack)
    active.setup()
    caller, callee = active.legs
    caller.sip.settimeout(2)
    for _ in range(2):
        denied, headers, uri, call_id = invite("7000", caller.address)
        call_id = call_id.split(": ", 1)[1]
        for _ in range(2):
            caller.sip.send(denied)
            reply = sip["expect"](caller.sip, "SIP/2.0", cseq="1 INVITE", status=503, call_id=call_id)
            assert reply.start == "SIP/2.0 503 Route Group Session Capacity Unavailable"
        caller.sip.send(wire([f"ACK {uri} SIP/2.0", *headers, "To: " + reply.fields["to"], "CSeq: 1 ACK"]))
        assert not select.select([callee.sip], [], [], .15)[0], "refused INVITE reached egress"
        assert sip["request"]("list")["calls"] == active.session_ids
    active.finish()
with ExitStack() as stack:
    next_call = sip["Call"](stack)
    next_call.setup()
    next_call.finish()
print(json.dumps({"distinct_refusals": 2, "retransmission_status": 503, "readmitted_after_bye": True,
                  "remaining_rtp_sessions": 0}))
