#!/usr/bin/env python3
"""Revalida um c2000 prospectivo com os gates do braço, sem conferir elegibilidade."""

import argparse
import json
from pathlib import Path

from compare_g729_capacity_pair import PROFILE, arm_result


def assess(run, replay_bytes):
    window, identity, report = arm_result(run, replay_bytes, "cpu6")
    if (
        report["requested_calls"] != 2000
        or report["requested_caps"] != 10
        or report["duration_s"] != 300
    ):
        raise ValueError("A prova exploratória exige c2000, 300 s e 10 CAPS")
    reception = report.get("sipp_application_receive")
    if (report.get("criteria", {}).get("sipp_application_receive") not in ("PASS", "FAIL")
            or reception is None or reception.get("expected_packets_per_call") != 10_000):
        raise ValueError("A prova exploratória exige os 10.000 quadros por ponta no laudo do SIPp")
    return {
        **report,
        "scope": "p4_rc1_prospective_c2000_exploratory",
        "profile": PROFILE,
        "runtime_revision": identity["revision"],
        "measurement_window": window,
        "capacity_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("replay", type=Path)
    args = parser.parse_args()
    report = assess(args.run, args.replay.read_bytes())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
