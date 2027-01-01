"""Alinha os eventos do canário instrumentado aos laudos de pausa RTP do c1720."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from compare_g729_c1720_rotation import inspect_run


PROBE = "/browser/probe/p4_console_probe.cjs"
RELAY_CPUS = [16, 18, 20, 22]


def phase_offsets(timing, start_epoch):
    anchor_ms = timing["epoch_ms"] - start_epoch * 1_000
    boundaries = {
        "navigation_start": timing["navigation_start_us"],
        "navigation_end": timing["navigation_end_us"],
        "sse_request": timing["sse"]["request_us"],
        "sse_headers": timing["sse"]["headers_us"],
        "telemetry_seen": timing["telemetry_us"],
        "logout_request": timing["logout"]["request_us"],
        "logout_response": timing["logout"]["response_us"],
    }
    for attempt, login in enumerate(timing["login"], start=1):
        boundaries[f"login_{attempt}_request"] = login["request_us"]
        boundaries[f"login_{attempt}_response"] = login["response_us"]
    return {name: anchor_ms + elapsed_us / 1_000 for name, elapsed_us in boundaries.items()}


def inspect_pair(control, measured, sip_ng_replay):
    control_id, baseline = inspect_run(control, RELAY_CPUS, console_delay_s=148)
    measured_id, diagnostic = inspect_run(measured, RELAY_CPUS, console_delay_s=148, sip_ng_replay=sip_ng_replay)
    expected = control_id["services"]["component_sha256"].pop(PROBE)
    instrumented = measured_id["services"]["component_sha256"].pop(PROBE)
    if expected == instrumented or control_id != measured_id:
        raise ValueError("A comparação exige o mesmo perfil +148 s com alteração apenas na sonda do Console.")
    result = json.loads((measured / "bridge/result.json").read_bytes())
    services = result["p4_full_services"]
    if services["console"]["status"] != "PASS":
        raise ValueError("A sonda precisa aprovar login, telemetria e logout.")
    timing = services["console"]["phase_timing"]
    offset_ms = phase_offsets(timing, result["window"]["start_epoch"])
    start_ms = 1_000 * diagnostic["console_start_offset_s"]
    end_ms = 1_000 * diagnostic["console_seen_offset_s"]
    if not all(start_ms <= stamp <= end_ms for stamp in offset_ms.values()):
        raise ValueError("Eventos do navegador fora do intervalo observado pelo executor.")
    return baseline, diagnostic, result, offset_ms, {"control": expected, "diagnostic": instrumented}


def pause_offsets(report, diagnostic, result, phases):
    start_epoch = result["window"]["start_epoch"]
    sample = report["capture"]
    if (report["result_sha256"] != diagnostic["result_sha256"]
            or not any(row["capture_file"]["sha256"] == report["capture_sha256"]
                       and row["capture_file"]["path"] == sample for row in result["rtp_samples"])):
        raise ValueError("Laudo de pausa desvinculado da captura original.")
    start_ms, end_ms = (stamp / 1_000_000 - start_epoch * 1_000
                        for stamp in report["egress_window_epoch_ns"])
    if start_ms >= end_ms:
        raise ValueError("Ordem inválida de quadros no laudo de pausa.")
    return {
        "ng_port": report["ng_port"],
        "packet_pairs": report["arrivals"],
        "duration_ms": report["egress_gap_us"] / 1_000,
        "start_offset_ms": round(start_ms, 3),
        "end_offset_ms": round(end_ms, 3),
        "start_relative_to_browser_event_ms": {
            name: round(start_ms - epoch_ms, 3) for name, epoch_ms in phases.items()
        },
        "end_relative_to_browser_event_ms": {
            name: round(end_ms - epoch_ms, 3) for name, epoch_ms in phases.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("measured", type=Path)
    parser.add_argument("pause_reports", type=Path, nargs="*")
    parser.add_argument("--sip-ng-replay", type=Path, required=True)
    args = parser.parse_args()
    replay = args.sip_ng_replay.read_bytes()
    baseline, diagnostic, result, phases, probe_hash = inspect_pair(args.control, args.measured, json.loads(replay))
    print(json.dumps({
        "capacity_eligible": False,
        "clock_scope": "playwright_callback_delivery_wall_anchored_from_monotonic_deltas",
        "browser_epoch_bracket_us": result["p4_full_services"]["console"]["phase_timing"]["epoch_bracket_us"],
        "probe_sha256": probe_hash,
        "diagnostic_sip_ng_replay_sha256": sha256(replay).hexdigest(),
        "controls": baseline,
        "diagnostic": diagnostic,
        "browser_events_offset_ms": {name: round(ms, 3) for name, ms in phases.items()},
        "pauses": [pause_offsets(json.loads(path.read_bytes()), diagnostic, result, phases)
                   for path in args.pause_reports],
    }, indent=2))


if __name__ == "__main__":
    main()
