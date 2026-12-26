#!/usr/bin/env python3
"""Verify immediate fixed-codec failover and the one-session codec limit."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path
from runpy import run_path


FIXTURE = run_path(str(Path(__file__).with_name("check-transcode-profile-sip.py")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=24)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("--iterations must be positive")

    for iteration in range(1, args.iterations + 1):
        with ExitStack() as stack:
            call, primary = FIXTURE["endpoints"](stack, 8, True)
            FIXTURE["establish"](call, 8, primary=primary)
            FIXTURE["check_quota"](stack, call)
            call.finish()
        print(json.dumps({"iteration": iteration, "quota_rejection": 503,
                          "sessions_remaining": 0}), flush=True)


if __name__ == "__main__":
    main()
