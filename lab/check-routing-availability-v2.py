"""Exercise a dynamic V2 route with the producer writing to the live spool journal."""

import json
import os
from pathlib import Path
import runpy
import sys
import time


lab = Path(__file__).resolve().parent
probe_fixture = lab / "sipp/probe-trunks.py"
invite = runpy.run_path(str(probe_fixture))["invite"]
exercise_refusal = runpy.run_path(str(lab / "check-routing-availability-sip.py"))["exercise"]
output, commercial, journal = map(Path, sys.argv[1:4])
opensips = int(sys.argv[4])
responder = int(sys.argv[5])


def wait_for_probe(trunk, state, count):
    needle = f"Luminor trunk probe {trunk} {state}"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        os.kill(opensips, 0)
        os.kill(responder, 0)
        if (output / "opensips.log").read_text(errors="replace").count(needle) >= count:
            return
        time.sleep(.15)
    raise AssertionError(f"expected probe transition {count}: {needle}")


respond = output / "respond"
silence = output / "silence-all"
wait_for_probe("operator_a", "up (200)", 1)
wait_for_probe("operator_b", "up (200)", 1)
respond.unlink()
wait_for_probe("operator_a", "down (timeout)", 1)
invite("during", caller_user="6000")
silence.touch()
wait_for_probe("operator_b", "down (timeout)", 1)
report = exercise_refusal(journal, commercial, "probe-dynamic", "operators", "6000")
silence.unlink()
respond.touch()
wait_for_probe("operator_a", "up (200)", 2)
wait_for_probe("operator_b", "up (200)", 2)
invite("recovered", caller_user="6000")

lines = (output / "responder.log").read_text().splitlines()
hops = [line for line in lines if line.startswith("INVITE ")]
assert hops == ["INVITE during 192.168.56.31", "INVITE recovered 192.168.56.30"], hops
uris = [line.split()[-1] for line in lines if line.startswith("RURI ")]
assert uris == ["sip:837000@192.168.56.31:5060", "sip:827000@192.168.56.30:5060"], uris
report["admitted_invites"] = [{"case": "during", "request_uri": uris[0]},
                              {"case": "recovered", "request_uri": uris[1]}]
print(json.dumps(report))
