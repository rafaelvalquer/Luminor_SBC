"""Measure persistence of aged matched RTP pairs in archived Bridge recuts."""

import argparse
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB / "capacity"))
from audit_bridge_pause_drain import read_sample, shard_routes
from audit_guest_clock import inspect
from audit_g729_rtp_backlog import collect, p99


AGE_US = 5_000


def aged_episodes(pairs):
    """Use half-open intervals while a pair exceeds the observed age threshold."""
    events = Counter()
    for entry, finish in pairs:
        if finish - entry > AGE_US:
            events[entry + AGE_US] += 1
            events[finish] -= 1
    pending = 0
    episodes = []
    for stamp, change in sorted(events.items()):
        before = pending
        pending += change
        if not before and pending:
            start = stamp
            peak = pending
        elif pending:
            peak = max(peak, pending)
        elif before:
            episodes.append((start, stamp, peak))
    if pending:
        raise RuntimeError("As chegadas e saídas do pareamento não fecharam")
    return sorted(episodes, key=lambda row: (row[1] - row[0], row[2]), reverse=True)


def egress_gap_with_own_aged_pairs(pairs, egress, start, end):
    longest = None
    for left, right, _ in aged_episodes(pairs):
        left, right = max(left, start), min(right, end)
        if left >= right:
            continue
        edges = [left, *egress[bisect_right(egress, left):bisect_left(egress, right)], right]
        first, last = max(zip(edges, edges[1:]), key=lambda edge: edge[1] - edge[0])
        if longest is None or last - first > longest[1] - longest[0]:
            longest = first, last
    return longest


def episode_summary(groups, episode, origin, clock_intervals):
    start, end, peak = episode
    traffic = {}
    for group, pairs in sorted(groups.items()):
        spans = [(entry, finish) for entry, finish in pairs if entry < end and finish >= start]
        delays = [
            finish - entry for entry, finish in spans
            if finish - entry > AGE_US and entry + AGE_US < end and start < finish
        ]
        egress = sorted(finish for _, finish in spans if start <= finish < end)
        gap = egress_gap_with_own_aged_pairs(spans, egress, start, end)
        traffic[group] = {
            "ingress": sum(start <= entry < end for entry, _ in spans),
            "egress": len(egress),
            "delayed_pairs_crossing_episode": len(delays),
            "maximum_delay_us": max(delays, default=0),
            "longest_gap_with_own_aged_pairs": None if gap is None else {
                "start_after_sustained_us": gap[0] - origin,
                "duration_us": gap[1] - gap[0],
                "matched_ingress_during_gap": sum(gap[0] < entry < gap[1] for entry, _ in spans),
            },
        }
    return {
        "start_after_sustained_us": start - origin,
        "end_after_sustained_us": end - origin,
        "duration_us": end - start,
        "peak_aged_pairs": peak,
        "intersects_detected_clock_change": any(a < end and start < b for a, b in clock_intervals),
        "by_ng_direction": traffic,
    }


def audit(run, recut):
    bridge = run / "bridge"
    result, sample, capture, capture_hash, codec = read_sample(bridge / "result.json", recut)
    if result["mode"] != "bridge" or codec != "PCMA":
        raise ValueError("A prova exige Bridge PCMA")
    clock = inspect(bridge, 0.25)
    result_hash = clock["inputs_sha256"]["result.json"]
    manifest = dict(reversed(line.split("  ", 1)) for line in
                    (bridge / "manifest.sha256").read_text().splitlines())
    if manifest[capture.name] != capture_hash or manifest["result.json"] != result_hash:
        raise ValueError("Recorte ou resultado fora do manifesto")
    by_ng = {row["ng_port"]: (row["port_min"], row["port_max"]) for row in result["p4"]["daemons"]}
    peers = {}
    ports = {}
    routes = {}
    for index, ng, caller, callee in shard_routes(result):
        peers[caller] = (index, 0)
        peers[callee] = (index, 1)
        ports[index] = by_ng[ng]
        routes[index] = ng
    window = sample["payload_window_epoch"]
    pairs, ambiguous, inversions = collect(capture, window, peers, ports, payload_type=8)
    grouped = defaultdict(list)
    for (shard, direction), rows in pairs.items():
        name = f"{routes[shard]}/{('forward', 'reverse')[direction]}"
        grouped[name].extend((round(ingress[0] * 1e6), round(egress[0] * 1e6)) for ingress, egress in rows)
    all_pairs = [pair for rows in grouped.values() for pair in rows]
    if not all_pairs:
        raise ValueError("Nenhum par RTP validado")
    episodes = aged_episodes(all_pairs)
    changes = [(round(row["wall_before_epoch"] * 1e6), round(row["wall_after_epoch"] * 1e6))
               for row in clock["changes"]]
    origin = round(result["window"]["start_epoch"] * 1e6)
    return {
        "recut": recut,
        "capture_sha256": capture_hash,
        "result_sha256": result_hash,
        "sampler_sha256": clock["inputs_sha256"]["sampler.jsonl"],
        "age_threshold_us": AGE_US,
        "matched_pairs": len(all_pairs),
        "ambiguous_keys_excluded": len(ambiguous),
        "inversions_excluded": inversions,
        "matched_p99_us": p99([egress - ingress for ingress, egress in all_pairs]),
        "matched_above_age_threshold": sum(egress - ingress > AGE_US for ingress, egress in all_pairs),
        "detected_clock_changes_intersecting_capture": sum(
            left < round(window[1] * 1e6) and round(window[0] * 1e6) < right for left, right in changes
        ),
        "longest_episode": episode_summary(grouped, episodes[0], origin, changes) if episodes else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("recut", type=int)
    arguments = parser.parse_args()
    print(json.dumps(audit(arguments.run, arguments.recut), indent=2, ensure_ascii=False))
