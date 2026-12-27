#!/usr/bin/env python3
"""Exercise normal calls, CANCEL and timeout against installed OpenSIPS."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path
import socket
import time

from rtpengine_ng import request
from sip_cancel import CALLER, SBC, cancel_call, finish, invite


def direct_timeout(stack, sip, caller, survivors):
    alternate = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    alternate.bind(("192.168.56.31", 5060))
    attempt = invite("7001", CALLER[0])
    started = time.monotonic()
    caller.send(attempt[0])
    forwarded = sip["expect"](alternate, "INVITE")
    sip["validate_sdp"](forwarded.body, "sendrecv")
    pending = set(request("list")["calls"])
    assert survivors < pending and len(pending - survivors) == 1, pending

    # The UAS stays silent. OpenSIPS must finish the pending transaction.
    caller.settimeout(max(0.1, started + 45 - time.monotonic()))
    finish(caller, attempt, 408)
    elapsed = round(time.monotonic() - started, 3)
    assert elapsed <= 45, elapsed

    deadline = time.monotonic() + 3
    while True:
        remaining = set(request("list")["calls"])
        if remaining == survivors:
            break
        assert survivors <= remaining <= pending and time.monotonic() < deadline, remaining
        time.sleep(.05)
    return {"egress_call_id": forwarded.fields["call-id"], "timeout_seconds": elapsed,
            "pending_sessions": len(pending), "surviving_sessions": len(remaining)}


def check_timeout(sip, concurrent):
    with ExitStack() as stack:
        if not concurrent:
            caller = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            caller.bind(CALLER)
            caller.connect(SBC)
            evidence = direct_timeout(stack, sip, caller, set())
        else:
            call = sip["Call"](stack)
            call.setup()
            call.sample("before-timeout")
            caller = call.legs[0].sip
            evidence = direct_timeout(stack, sip, caller, set(call.session_ids))
            call.sample("after-timeout")
            assert list(call.received.values()) == [[sip["WIDTH"], sip["WIDTH"]]] * 2, call.received
            call.finish()
            evidence["samples"] = call.received
    return {**evidence, "remaining_sessions": 0}


def run(out, scenario):
    sip = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
    sip["wait_empty_media"]()
    if scenario in ("direct-cancel", "direct-cancel-ringing"):
        options = {"early_ringing": True} if scenario == "direct-cancel-ringing" else {}
        egress = cancel_call(sip["ENDPOINTS"][1], expected_payload=8, **options)
        sip["wait_empty_media"]()
        evidence = {"egress_call_id": egress, "remaining_sessions": 0}
    elif scenario in ("reinvite-cancel-caller", "reinvite-cancel-callee"):
        side = int(scenario == "reinvite-cancel-callee")
        sip["run"]("deferred", side, 487, cancel=True)
        evidence = {"cancel_side": scenario.rsplit("-", 1)[-1], "remaining_sessions": 0}
    elif scenario in ("direct-timeout", "concurrent-timeout"):
        evidence = check_timeout(sip, concurrent=scenario == "concurrent-timeout")
    else:
        with ExitStack() as stack:
            call = sip["Call"](stack)
            call.setup()
            call.sample("direct")
            samples = call.received["direct"]
            assert samples == [sip["WIDTH"], sip["WIDTH"]], samples
            call.finish()
            evidence = {"samples": samples, "remaining_sessions": 0}
    (out / "result.json").write_text(json.dumps(evidence) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("scenario", choices=("direct-before", "direct-cancel", "direct-cancel-ringing", "direct-after",
                                             "direct-timeout", "concurrent-timeout", "reinvite-cancel-caller",
                                             "reinvite-cancel-callee"))
    args = parser.parse_args()
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    run(args.output, args.scenario)
