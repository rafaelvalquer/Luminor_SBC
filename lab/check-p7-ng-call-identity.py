"""Check that two isolated synthetic dialogs have distinct live NG identities."""
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import time


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
Call, request, width = sip["Call"], sip["request"], sip["WIDTH"]


def active():
    return set(request("list")["calls"])


assert not active()
with ExitStack() as stack:
    first = Call(stack, ssrc_base=0x12340001)
    first.setup()
    first.sample("call-a")
    assert first.received["call-a"] == [width, width]
    first_id, = first.session_ids
    first.hangup()
    first_end = time.monotonic()
assert active() == {first_id}, "the terminal retention control did not hold the first session"

with ExitStack() as stack:
    second = Call(stack, ssrc_base=0x12340002)
    second.establish()
    observed = active()
    assert first_id in observed, "the retained first session disappeared when the second began"
    new_ids = observed - {first_id}
    assert len(new_ids) == 1, ("NG identity was reused while the first session was retained", len(observed))
    second_id, = new_ids
    # O sampler também confere a lista NG. Durante a sobreposição, A está
    # intencionalmente retida além de B, embora só B transporte RTP.
    second.session_ids = [first_id, second_id]
    second.sample("call-b-before-expiry")
    assert second.received["call-b-before-expiry"] == [width, width]
    # Preserve the daemon's 30-second terminal retention and verify that the
    # first dialog's expiry cannot remove the established second dialog.
    deadline = first_end + 40
    while first_id in active():
        assert time.monotonic() < deadline, "the retained first session failed to expire"
        time.sleep(.25)
    assert time.monotonic() - first_end >= 25, "the first session expired before its configured retention"
    assert active() == {second_id}, "the first dialog's expiry altered the second session"
    second.session_ids = [second_id]
    second.sample("call-b-after-expiry")
    assert second.received["call-b-after-expiry"] == [width, width]
    second.hangup()
    second_end = time.monotonic()
assert active() == {second_id}, "the terminal retention policy changed"
deadline = second_end + 40
while active():
    assert time.monotonic() < deadline, "the second session failed to expire"
    time.sleep(.25)
assert time.monotonic() - second_end >= 25, "the second session expired before its configured retention"
print(json.dumps({"distinct_ng_identities": 2, "media_bidirectional": True,
                  "terminal_retention": "verified", "remaining_sessions": 0}))
