#!/usr/bin/env python3
"""Cruza atrasos UDP com esperas prontas rastreadas nas threads RTPengine."""

import argparse
import json
from pathlib import Path

from audit_bridge_udp_stage import digest
from audit_p4_udp_stage import SCOPES


def ready_overlap(intervals, start, end):
    return sum(max(0, min(end, stop) - max(start, begin)) for begin, stop, _, _ in intervals)


def correlate_forwarding(udp, window, uncertainty):
    timeline = window.get("ready_intervals")
    if timeline is None:
        raise ValueError("Regenere o relatório tracefs com o exportador de esperas G.729.")
    if timeline["ng_port"] != udp["ng_port"]:
        raise ValueError("As esperas prontas pertencem a outra instância.")
    by_tid = timeline["by_host_tid"]
    low, high = udp["wall_clock_offset_ns"]
    start, stop = window["window_host_monotonic_ns"]
    for intervals in by_tid.values():
        previous = start
        for begin, end, _, _ in intervals:
            if not previous <= begin < end <= stop:
                raise ValueError("Linha do tempo de esperas prontas inválida.")
            previous = end

    rows = []
    for packet in udp["longest_unique_forwarding"]:
        recv_waits = by_tid[str(packet["recv_host_tid"])]
        send_waits = by_tid[str(packet["send_host_tid"])]
        ingress = packet["ingress_realtime_ns"]
        received = packet["recv_return_monotonic_ns"]
        sent = packet["send_enter_monotonic_ns"]
        first_ingress, last_ingress = ingress - high - uncertainty, ingress - low + uncertainty
        rows.append({
            **packet,
            "observed_ready_wait_before_recv_lower_ns": ready_overlap(recv_waits, last_ingress, received),
            "observed_ready_wait_before_recv_upper_ns": ready_overlap(recv_waits, first_ingress, received),
            "recv_thread_ready_wait_until_send_entry_ns": ready_overlap(recv_waits, received, sent),
            "send_thread_ready_wait_since_recv_return_ns": ready_overlap(send_waits, received, sent),
            "packet_interval_crosses_window": first_ingress < start or last_ingress > stop or sent > stop,
        })
    return {
        "status": "PASS" if rows else "INCONCLUSIVE",
        "scope": "observed_ready_wait_overlap_not_causal_attribution",
        "capacity_eligible": False,
        "ng_port": udp["ng_port"], "clock_uncertainty_used_ns": uncertainty, "packets": rows,
    }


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
    if "longest_unique_forwarding" in udp:
        return correlate_forwarding(udp, window, uncertainty)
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


def attribute_wait_occupants(window, snapshots, calibration):
    """Vincula uma tarefa da rodada à espera somente com a mesma geração em ambas as bordas."""
    allowed = {"cdr-spool", "node-agent", "management-api", "trial_other"}
    task_map = {row["host_tid"]: (row["pidns"], row["local_tid"], row["start_ticks"]) for row in calibration}
    if not task_map or len(task_map) != len(calibration) or len(set(task_map.values())) != len(task_map):
        raise ValueError("Ocupação requer calibração dos namespaces de TID dos serviços.")
    previous_end = 0
    records = []
    for snapshot in snapshots:
        begin, end = snapshot["monotonic_ns"], snapshot["scan_end_monotonic_ns"]
        if snapshot["status"] != "ok" or not previous_end < begin <= end:
            raise ValueError("Coleta de TIDs inválida ou fora da ordem monotônica.")
        threads = {(row["pidns"], row["namespace_tid"], row["start_ticks"]): row
                   for row in snapshot["threads"]}
        if len(threads) != len(snapshot["threads"]) or any(row["class"] not in allowed for row in threads.values()):
            raise ValueError("Mapa de TIDs próprios ambíguo ou fora do escopo.")
        records.append((begin, end, threads))
        previous_end = end
    if not records:
        raise ValueError("Coleta de TIDs próprios vazia.")

    waits = []
    for wait in window["cpu_occupancy"]["poller_longest_waits"]:
        if wait["window_clipped"] or "untracked_tid_scheduled_ns" not in wait:
            continue
        start, stop = wait["window_monotonic_ns"]
        before = next((row for row in reversed(records) if row[1] <= start), None)
        after = next((row for row in records if row[0] >= stop), None)
        if before is None or after is None or after[0] - before[1] > 3_000_000_000:
            raise ValueError("Coleta de TIDs sem cobertura próxima da espera do poller.")
        occupants = []
        for host_tid, duration in wait["untracked_tid_scheduled_ns"].items():
            calibrated = task_map.get(int(host_tid))
            first, last = (record[2].get(calibrated) for record in (before, after))
            identity = ("tid", "tgid", "class")
            verified = first is not None and last is not None and all(first[key] == last[key] for key in identity)
            occupants.append({"host_tid": int(host_tid), "scheduled_ns": duration,
                              "class": first["class"] if verified else "unknown",
                              "same_trial_generation_at_both_edges": verified})
        waits.append({"ng_port": wait["ng_port"], "poller_host_tid": wait["host_tid"],
                      "window_monotonic_ns": wait["window_monotonic_ns"],
                      "snapshot_bounds_monotonic_ns": (before[1], after[0]), "occupants": occupants})
    return waits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("udp_audit", type=Path)
    parser.add_argument("scheduler_audit", type=Path)
    parser.add_argument("--lab-tids", type=Path, help="Snapshot privado dos TIDs da rodada nativa.")
    args = parser.parse_args()
    try:
        udp = json.loads(args.udp_audit.read_bytes())
        scheduler = json.loads(args.scheduler_audit.read_bytes())
        report = correlate(udp, scheduler)
        report["inputs_sha256"] = {"udp_audit": digest(args.udp_audit), "scheduler_audit": digest(args.scheduler_audit)}
        if args.lab_tids is not None:
            if udp["scope"] != SCOPES["passthrough_g729", "G729", 22253]:
                raise ValueError("A atribuição de tarefas próprias exige o diagnóstico nativo G.729.")
            with args.lab_tids.open(encoding="utf-8") as stream:
                snapshots = (json.loads(line) for line in stream)
                report["longest_poller_wait_occupants"] = attribute_wait_occupants(
                    scheduler["windows"]["first_rtp_sample"], snapshots,
                    scheduler.get("diagnostic_service_tasks", []))
            report["inputs_sha256"]["lab_tids"] = digest(args.lab_tids)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
