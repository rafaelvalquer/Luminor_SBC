"""Vincula as amostras SOCK_DIAG da NG 22253 ao pico RTP no mesmo ensaio."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


def read_sealed(path):
    data = path.read_bytes()
    return json.loads(data), sha256(data).hexdigest()


def audit(run, peak_path):
    peak, peak_hash = read_sealed(peak_path)
    verdict, verdict_hash = read_sealed(run / "native-sockdiag-status.json")
    report, report_hash = read_sealed(run / "native-sockdiag-queues.json")
    request, request_hash = read_sealed(run / "native-sockdiag-request.json")
    manifest, manifest_hash = read_sealed(run / "native-sockdiag-relays.json")
    result, result_hash = read_sealed(run / "bridge/result.json")
    if (
        peak["scope"] != "diagnostic_guest_scheduler_occupancy_around_matched_rtp_peak"
        or peak["capacity_eligible"] or peak["result_sha256"] != result_hash
        or result.get("native_sockdiag_requested") is not True
        or result.get("sched_diagnostic_profile") != "g729-c2000-api6"
        or request["scope"] != "g729-c2000-api6"
        or peak["rtp_sample"] != result.get("bridge_sched_rtp_sample")
        or peak["rtp_sample"] != request.get("rtp_sample", 1)
        or peak["rtp_sample"] != verdict.get("rtp_sample", 1)
        or peak["rtp_sample"] != manifest.get("rtp_sample", 1)
        or (peak["rtp_sample"] == 2 and (
            manifest.get("request_sha256") != request_hash or result.get("native_sockdiag_rtp_sample") != 2
        ))
        or verdict["status"] != "PASS_DIAGNOSTIC" or verdict["ng_port"] != 22253
        or verdict["cpu_affinity"] != [0] or verdict["smt"] != [0, 1] or verdict["nice"] != 19
        or verdict["sampler_exit_status"] != 0 or verdict["report_sha256"] != report_hash
        or verdict["request_sha256"] != request_hash or report["manifest_sha256"] != manifest_hash
        or report["scope"] != "g729_c2000_rtp_udp_queues_diagnostic"
        or report["clock"] != "CLOCK_MONOTONIC" or report["socket_table_source"] != "sock_diag"
        or report["interval_ns"] != 20_000_000 or report["samples"] < 270
        or report["focus_ng_port"] != 22253
        or peak["trace_target_start_ns"] != request["target_start_ns"]
        or verdict["target_start_ns"] != request["target_start_ns"]
        or report["scheduled_start_monotonic_ns"] != request["target_start_ns"]
        or report["scheduled_end_monotonic_ns"] != request["target_start_ns"] + 6_000_000_000
    ):
        raise ValueError("As evidências de filas, RTP ou escalonamento não pertencem ao mesmo diagnóstico selado")

    at = peak["peak_monotonic_ns"]
    uncertainty = peak["peak_clock_uncertainty_ns"]
    lower, upper = peak["peak_monotonic_bounds_ns"]
    if not report["scheduled_start_monotonic_ns"] <= lower <= upper <= report["scheduled_end_monotonic_ns"]:
        raise ValueError("O pico RTP ficou fora da janela de filas UDP")

    observations = report["observations"]
    if len(observations) != report["samples"] or any(
        item["start_monotonic_ns"] >= item["end_monotonic_ns"] or item["by_ng_port"]["22253"] is None
        for item in observations
    ) or any(first["end_monotonic_ns"] > second["start_monotonic_ns"]
             for first, second in zip(observations, observations[1:])):
        raise ValueError("As amostras da NG 22253 têm cobertura incompleta")
    before = [item for item in observations if item["end_monotonic_ns"] <= lower]
    after = [item for item in observations if item["start_monotonic_ns"] >= upper]
    if not before or not after:
        raise ValueError("As amostras não cercam o pico RTP")

    def relative(item):
        start, end = item["start_monotonic_ns"], item["end_monotonic_ns"]
        relation = "before" if end <= lower else "after" if start >= upper else "overlaps_peak"
        return {
            "start_ms_from_peak": (start - at) / 1e6,
            "end_ms_from_peak": (end - at) / 1e6,
            "scan_ns": item["scan_ns"],
            "relation_to_peak_bounds": relation,
            **item["by_ng_port"]["22253"],
        }

    adjacent = [item for item in observations if before[-1]["start_monotonic_ns"]
                <= item["start_monotonic_ns"] <= after[0]["start_monotonic_ns"]]
    return {
        "scope": "diagnostic_sockdiag_queues_near_rtp_peak",
        "capacity_eligible": False,
        "ng_port": 22253,
        "rtp_sample": peak["rtp_sample"],
        "result_sha256": result_hash,
        "rtp_peak_summary_sha256": peak_hash,
        "sampler_status_sha256": verdict_hash,
        "sampler_report_sha256": report_hash,
        "rtp_peak_after_sustained_s": peak["peak_after_sustained_s"],
        "clock_uncertainty_ms": uncertainty / 1e6,
        "rtp_peak_pending_matches": peak["peak_pending_matches"],
        "udp_scans_adjacent_to_peak": [relative(item) for item in adjacent],
        "socket_cohort": {
            "stable": report["by_ng_port"]["22253"]["stable_sockets"],
            **{key: report["ownership"][key] for key in
               ("start_media_sockets", "new_media_inodes_seen", "lost_or_changed_during_window",
                "lost_or_changed_at_final_check")},
        },
        "gap_between_verified_before_and_after_scans_ms": (
            after[0]["start_monotonic_ns"] - before[-1]["end_monotonic_ns"]
        ) / 1e6,
        "sample_coverage": {
            key: report[key] for key in ("interval_ns", "samples", "missed_slots", "max_gap_ns", "max_scan_ns")
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("peak", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.peak), indent=2))
