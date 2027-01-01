"""Cruza um pico de RTP pareado com a ocupação do escalonador do guest."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import file_digest
import json
from pathlib import Path
import sys


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def audit(bridge, backlog_path, scheduler_path, network_code):
    sys.path.insert(0, str(network_code))
    from audit_virtio_sched_trace import (
        checked_cpus, checked_tasks, clock_window, occupancy_intervals, read_events,
    )

    backlog = json.loads(backlog_path.read_bytes())
    scheduler = json.loads(scheduler_path.read_bytes())
    recut = scheduler["rtp_sample"]
    window_name = "first_rtp_sample" if recut == 1 else f"rtp_sample_{recut}"
    window = scheduler["windows"][window_name]
    if (scheduler["scope"] != "diagnostic_g729_c2000_sched" or scheduler["capacity_eligible"]
            or recut not in (1, 2) or window["status"] != "PASS"):
        raise ValueError("O laudo precisa validar o recorte selecionado do diagnóstico G.729")

    inputs = scheduler["inputs_sha256"]
    for name in ("result.json", "bridge-sched-meta.json", "bridge-sched-trace.txt"):
        if inputs[name] != digest(bridge / name):
            raise ValueError(f"O artefato {name} diverge da auditoria do escalonador")
    result = json.loads((bridge / "result.json").read_bytes(), parse_float=Decimal)
    sample = result["rtp_samples"][recut - 1]
    matched = backlog["samples"][recut - 1]
    if (backlog["result_sha256"] != inputs["result.json"]
            or sample["capture_file"]["path"] != matched["capture"]
            or sample["capture_file"]["sha256"] != matched["pcap_sha256"]
            or inputs[matched["capture"]] != matched["pcap_sha256"]):
        raise ValueError("O pareamento RTP pertence a outro recorte ou a outra execução")

    peak = matched["all"]
    peak_wall = sample["payload_window_epoch"][0] + Decimal(str(peak["peak_pending_after_window_ms"])) / 1000
    meta = json.loads((bridge / "bridge-sched-meta.json").read_bytes())
    trace_target = meta["sampling"]["target_start_ns"]
    tasks = checked_tasks(meta["tasks"])
    cpus = checked_cpus(meta["overruns"])
    media_cpus = set(meta["occupancy_cpus"])
    start, end = meta["tracing_start_ns"], meta["tracing_end_ns"]
    with (bridge / "bridge-sched-trace.txt").open() as trace:
        events = read_events(trace, tasks, cpus, start, end, media_cpus)
    occupancy, _, _, _ = occupancy_intervals(events, tasks, media_cpus)
    pollers = {row["pinned_cpu"]: row["host_tid"] for row in window["tasks"] if row["comm"] == "poller"}
    if pollers.keys() != media_cpus:
        raise ValueError("O laudo não cobre um poller por CPU de mídia")

    tick = Decimal("0.000001")
    _, (peak_left, peak_right), peak_uncertainty = clock_window(meta["anchors"], {
        "host_window_start": peak_wall - tick,
        "host_window_end": peak_wall + tick,
    }, start, end)
    surrounding_windows = []
    for half_ms in (5, 10, 25):
        half = Decimal(half_ms) / 1000
        _, (left, right), uncertainty = clock_window(meta["anchors"], {
            "host_window_start": peak_wall - half,
            "host_window_end": peak_wall + half,
        }, start, end)
        if not window["window_host_monotonic_ns"][0] <= left < right <= window["window_host_monotonic_ns"][1]:
            raise ValueError("O intervalo do pico extrapola o recorte RTP validado")
        summary = {}
        for cpu in sorted(media_cpus):
            duration = Counter()
            for a, b, category, tid in occupancy[cpu]:
                overlap = min(b, right) - max(a, left)
                if overlap > 0:
                    duration["poller" if tid == pollers[cpu] else category] += overlap
            duration["unknown"] = right - left - sum(duration.values())
            summary[cpu] = {name: round(ns / 1e6, 6) for name, ns in sorted(duration.items())}
        surrounding_windows.append({
            "half_window_ms": half_ms, "clock_uncertainty_ms": max(uncertainty) / 1e6,
            "guest_scheduler_occupancy_ms_by_cpu": summary,
        })
    peak_monotonic = (peak_left + peak_right) // 2
    peak_bounds = [peak_left - peak_uncertainty[0], peak_right + peak_uncertainty[1]]
    return {
        "scope": "diagnostic_guest_scheduler_occupancy_around_matched_rtp_peak",
        "capacity_eligible": False,
        "rtp_sample": recut,
        "result_sha256": inputs["result.json"],
        "scheduler_audit_sha256": digest(scheduler_path),
        "rtp_backlog_audit_sha256": digest(backlog_path),
        "peak_after_sustained_s": float(peak_wall - result["window"]["start_epoch"]),
        "trace_target_start_ns": trace_target,
        "peak_monotonic_ns": peak_monotonic,
        "peak_monotonic_bounds_ns": peak_bounds,
        "peak_clock_uncertainty_ns": max(peak_monotonic - peak_bounds[0], peak_bounds[1] - peak_monotonic),
        "peak_pending_matches": peak["peak_pending_matches"],
        "softirq_collected": window["cpu_occupancy"]["softirq_collected"],
        "windows": surrounding_windows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("bridge", "backlog", "scheduler", "network_code"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.bridge, args.backlog, args.scheduler, args.network_code), indent=2))
