#!/usr/bin/env python3
"""Cruza os ingressos UDP mais lentos com a maior espera pronta do mesmo poller."""

import argparse
import json
from pathlib import Path

from audit_bridge_udp_stage import digest
from audit_p4_udp_stage import SCOPES


def correlate(udp, scheduler):
    if udp["status"] != "PASS" or udp["scope"] not in SCOPES.values():
        raise ValueError("Relatório UDP fora do escopo.")
    hashes = ("result.json", "rtp_sample.pcap", "bridge-sched-meta.json")
    if any(udp["inputs_sha256"][name] != scheduler["inputs_sha256"][name] for name in hashes):
        raise ValueError("Captura, execução ou tracefs incompatível entre relatórios.")

    window = scheduler["windows"]["first_rtp_sample"]
    if window["status"] != "PASS" or window["window_host_monotonic_ns"] != udp["trace_payload_window_monotonic_ns"]:
        raise ValueError("A janela tracefs não corresponde ao recorte UDP.")
    uncertainty = max(udp["trace_clock_uncertainty_ns"])
    if uncertainty != max(window["window_boundary_uncertainty_ns"]):
        raise ValueError("Auditores registraram incertezas de relógio diferentes.")
    waits = {row["host_tid"]: row for row in window["cpu_occupancy"]["poller_longest_waits"]
             if row["ng_port"] == udp["ng_port"] and not row["window_clipped"]}
    low, high = udp["wall_clock_offset_ns"]
    rows = []
    for packet in udp["longest_unique_ingress_to_recv_return"]:
        wait = waits[packet["host_tid"]]
        start, end = wait["window_monotonic_ns"]
        at = packet["ingress_realtime_ns"]
        received = packet["recv_return_monotonic_ns"]
        last_ingress = at - low + uncertainty
        first_ingress = at - high - uncertainty
        rows.append({
            **packet,
            "estimated_overlap_ns": max(0, min(received, end) - max(at - high, start)),
            "overlap_lower_bound_ns": max(0, min(received, end) - max(last_ingress, start)),
            "overlap_upper_bound_ns": max(0, min(received, end) - max(first_ingress, start)),
            "recv_entry_after_dispatch_ns": packet["recv_enter_monotonic_ns"] - end,
        })
    if not rows:
        raise ValueError("Sem pacotes únicos para correlacionar.")
    return {
        "status": "PASS", "scope": "overlap_not_causal_attribution", "capacity_eligible": False,
        "ng_port": udp["ng_port"], "clock_uncertainty_used_ns": uncertainty,
        "poller_waits": list(waits.values()), "packets": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("udp_audit", type=Path)
    parser.add_argument("scheduler_audit", type=Path)
    args = parser.parse_args()
    try:
        udp = json.loads(args.udp_audit.read_bytes())
        scheduler = json.loads(args.scheduler_audit.read_bytes())
        report = correlate(udp, scheduler)
        report["inputs_sha256"] = {"udp_audit": digest(args.udp_audit), "scheduler_audit": digest(args.scheduler_audit)}
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
