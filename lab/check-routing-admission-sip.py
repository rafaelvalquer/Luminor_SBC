"""Exercise real session and rate refusals before egress."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import select
import time

from sip_cancel import invite, wire


REASONS = {
    "group": "Route Group Session Capacity Unavailable",
    "first-slot": "Trunk Session Capacity Unavailable",
    "rate": "Global Call Rate Exceeded",
}


def expect_refusal(sip, caller, reason):
    denied, headers, uri, call_id = invite("7000", caller.address)
    call_id = call_id.split(": ", 1)[1]
    for _ in range(2):
        caller.sip.send(denied)
        reply = sip["expect"](caller.sip, "SIP/2.0", cseq="1 INVITE", status=503, call_id=call_id)
        assert reply.start == f"SIP/2.0 503 {reason}", reply.start
    caller.sip.send(wire([f"ACK {uri} SIP/2.0", *headers, "To: " + reply.fields["to"], "CSeq: 1 ACK"]))


def run(case):
    sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
    with ExitStack() as stack:
        active = sip["Call"](stack)
        started = time.monotonic()
        active.setup()
        caller, callee = active.legs
        for _ in range(2):
            expect_refusal(sip, caller, REASONS[case])
        refusals_acked = time.monotonic()
        if case == "rate":
            assert refusals_acked - started < .8, "CAPS refusals exceeded the configured one-second window"
        assert not select.select([callee.sip], [], [], .15)[0], "refused INVITE reached egress"
        assert sip["request"]("list")["calls"] == active.session_ids
        active.finish()
    if case == "rate":
        # The rate allowance ages out separately from the dialog and its media.
        time.sleep(max(0, refusals_acked + 1.2 - time.monotonic()))
    with ExitStack() as stack:
        next_call = sip["Call"](stack)
        next_call.setup()
        next_call.finish()
        assert not sip["request"]("list")["calls"]
    print(json.dumps({"case": case, "distinct_refusals": 2, "retransmission_status": 503,
                      "readmitted_after_bye": True, "waited_for_rate_window": case == "rate",
                      "remaining_rtp_sessions": 0}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=REASONS)
    run(parser.parse_args().case)
