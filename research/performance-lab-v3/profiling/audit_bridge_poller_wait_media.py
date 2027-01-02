"""Bind healthy Bridge media pairs to measured same-instance poller waits."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / "benchmarks/capacity-cps10/generator"))
from audit_g729_rtp_backlog import collect, digest, p99


def checked(path, expected):
    if digest(path) != expected:
        raise ValueError(f"SHA-256 divergente: {path.name}")


def latency_stats(pairs):
    values = [(finish[0] - entry[0]) * 1_000 for entry, finish in pairs]
    return {
        "packets": len(values),
        "p99_ms": round(p99(values), 3) if values else None,
        "max_ms": round(max(values), 3) if values else None,
        "above_5ms": sum(value > 5 for value in values),
    }


def audit(root, trace_summary_path, overlap_path):
    summary = json.loads(trace_summary_path.read_bytes())
    overlap = json.loads(overlap_path.read_bytes())
    if (summary["trace_status"] != "PASS" or summary["trace_overwritten_events"] != 0
            or overlap["trace_overwritten_events"] != 0 or overlap["trace_events"] != summary["trace_events"]
            or root.name.split("-")[-1] != overlap["run_id"]):
        raise ValueError("trace central incompleto ou de outra rodada")
    bridge = root / "bridge"
    manifest = dict(reversed(row.split("  ", 1)) for row in (bridge / "manifest.sha256").read_text().splitlines())
    hashes = overlap["input_sha256"]
    for file in ("bridge-sched-meta.json", "bridge-sched-trace.txt"):
        checked(bridge / file, hashes[file])
    result_path = bridge / "result.json"
    checked(result_path, manifest["result.json"])
    result = json.loads(result_path.read_bytes())
    if result["mode"] != "bridge" or result["classification"] != summary["recorded_classification"]:
        raise ValueError("resultado bruto não corresponde ao laudo de trace")
    sample = result["rtp_samples"][1]
    sample_name = Path(sample["capture_file"]["path"]).name
    capture = bridge / sample_name
    fingerprint = manifest[sample_name]
    if (sample["capture_file"]["sha256"] != fingerprint or sample["packet_cap_hit"]
            or sample["capture_log_dropped"] != "0 packets dropped by kernel"):
        raise ValueError("recorte PCMA sem prova de captura íntegra")
    checked(capture, fingerprint)
    bounds = sample["payload_window_epoch"]
    start, end = bounds
    peer_map = {shard[role]: (shard["index"], direction) for shard in result["parameters"]["shards"]
                for direction, role in enumerate(("uac_ip", "uas_ip"))}
    p4 = result["p4"]
    daemons = {item["set_id"]: item for item in p4["daemons"]}
    by_shard = {index: daemons[p4["ingress_trunk_sets"][f"pbx_{index}"]] for index, _ in peer_map.values()}
    ports = {index: (item["port_min"], item["port_max"]) for index, item in by_shard.items()}
    pairs, ambiguous, inversions = collect(capture, bounds, peer_map, ports, payload_type=8)
    by_ng_direction = defaultdict(list)
    for (shard, direction), group in pairs.items():
        by_ng_direction[(by_shard[shard]["ng_port"], direction)].extend(group)
    if len(by_ng_direction) != 4:
        raise ValueError("dois sentidos e duas instâncias precisam estar presentes")
    guard = max(summary["anchor_uncertainty_ns"]) / 1_000_000_000
    intervals = []
    for poller in overlap["pollers"]:
        ng = poller["ng_port"]
        for wait in poller["ready_waits_at_least_5ms"]:
            low = start + wait["start_ms_from_sample"] / 1000
            high = low + wait["length_ms"] / 1000
            if not start < low < high < end or high - low <= 2 * guard:
                raise ValueError("espera pronta sem recorte coberto")
            comparison = {}
            for direction, name in enumerate(("forward", "reverse")):
                group = by_ng_direction[(ng, direction)]
                arrived_during = [(a, b) for a,b in group if low + guard < a[0] < high - guard]
                forwarded_before_dispatch = sum(b[0] < high - guard for _,b in arrived_during)
                with_guard_outside = [(a, b) for a,b in group if b[0] < low-guard or a[0] > high+guard]
                comparison[name] = {
                    "arrived_during_guarded_wait": latency_stats(arrived_during),
                    "arrived_and_forwarded_inside_guarded_wait": forwarded_before_dispatch,
                    "pairs_outside_wait_with_guard": latency_stats(with_guard_outside),
                }
            intervals.append({
                "ng_port": ng, "start_ms_from_sample": wait["start_ms_from_sample"],
                "ready_wait_ms": wait["length_ms"], "same_instance_peer_running_ms": wait["peer_running_ms"],
                "pairs": comparison,
            })
    if not intervals:
        raise ValueError("nenhuma espera pronta coberta")
    return {
        "scope": "bridge_2x2_c1000_packet_pairs_during_poller_waits",
        "capacity_eligible": False,
        "recorded_classification": result["classification"],
        "scope_limit": "central PCMA recut with valid trace; full round stays invalid",
        "input_sha256": {**hashes, "result.json": manifest["result.json"], sample_name: fingerprint,
                         "trace_summary": digest(trace_summary_path), "poller_overlap_summary": digest(overlap_path)},
        "pcap_pairs": sum(map(len, by_ng_direction.values())),
        "ambiguous_pairs_excluded": len(ambiguous),
        "clock_inversions_excluded": inversions,
        "guard_ns_each_edge": round(guard * 1_000_000_000),
        "ready_waits": intervals,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "trace_summary", "poller_overlap_summary"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.trace_summary, args.poller_overlap_summary), indent=2))


if __name__ == "__main__":
    main()
