#!/usr/bin/env python3
"""Exercise normal calls and a direct CANCEL against installed OpenSIPS."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path

from sip_cancel import cancel_call


def run(out, scenario):
    sip = run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
    sip["wait_empty_media"]()
    if scenario == "direct-cancel":
        egress = cancel_call(sip["ENDPOINTS"][1], expected_payload=8)
        sip["wait_empty_media"]()
        evidence = {"egress_call_id": egress, "remaining_sessions": 0}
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
    parser.add_argument("scenario", choices=("direct-before", "direct-cancel", "direct-after"))
    args = parser.parse_args()
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}, "isolated guest required"
    run(args.output, args.scenario)
