"""Verify that rejection of a PCMA re-INVITE preserves established media."""
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import sys
import time


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
with ExitStack() as stack:
    call = sip["Call"](stack)
    call.setup()
    call.sample("original")
    proposed = sys.argv[1]
    call.renegotiate(0, "reject", rejected=503, proposed=proposed)
    assert all(received == [sip["WIDTH"]] * 2 for received in call.received.values()), call.received
    call.hangup()
    started = time.monotonic()
    assert set(sip["request"]("list")["calls"]) == set(call.session_ids)
    while sip["request"]("list")["calls"]:
        assert time.monotonic() - started < 40
        time.sleep(.25)
    assert time.monotonic() - started >= 25, "terminal retention was shortened"
print(json.dumps({"established_reinvite_status": 503, "media": call.received, "terminal_retention": "verified"}))
