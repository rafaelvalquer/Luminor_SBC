#!/usr/bin/env python3
"""Revalida um braço G.729 prospectivo do SBC completo com recepção SIPp exata."""

import argparse
import json
from pathlib import Path

from compare_g729_capacity_pair import PROFILE, arm_result


def assess(run, replay_bytes, *, calls=2000, duration_s=300):
    if calls not in (1720, 1860, 2000, 2400) or duration_s not in (300, 600):
        raise ValueError("Patamar ou janela fora do perfil prospectivo")
    window, identity, report = arm_result(run, replay_bytes, "cpu6")
    if (
        report["requested_calls"] != calls
        or report["requested_caps"] != 10
        or report["duration_s"] != duration_s
    ):
        raise ValueError(f"A prova exploratória exige c{calls}, {duration_s} s e 10 CAPS")
    reception = report.get("sipp_application_receive")
    expected_frames = calls * 50 // 10
    if (report.get("criteria", {}).get("sipp_application_receive") not in ("PASS", "FAIL")
            or reception is None or reception.get("expected_packets_per_call") != expected_frames):
        frames = f"{expected_frames:,}".replace(",", ".")
        raise ValueError(f"A prova exploratória exige os {frames} quadros por ponta no laudo do SIPp")
    return {
        **report,
        "scope": f"p4_rc1_prospective_c{calls}_exploratory",
        "profile": PROFILE,
        "runtime_revision": identity["revision"],
        "measurement_window": window,
        "capacity_eligible": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("replay", type=Path)
    parser.add_argument("--calls", type=int, choices=(1720, 1860, 2000, 2400), default=2000)
    parser.add_argument("--window", type=int, choices=(300, 600), default=300)
    args = parser.parse_args()
    report = assess(args.run, args.replay.read_bytes(), calls=args.calls, duration_s=args.window)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
