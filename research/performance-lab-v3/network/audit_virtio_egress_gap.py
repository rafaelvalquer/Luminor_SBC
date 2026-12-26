#!/usr/bin/env python3
"""Localiza ausência de egresso PCMA com ingressos no mesmo relógio do TAP."""

import argparse
from bisect import bisect_left, bisect_right
from itertools import pairwise
import json
from pathlib import Path

from analyze_ng_capture import ng_commands
from audit_veth_bridge import capture
from audit_virtio_bridge import SBC_IP, verify_load
from audit_virtio_cadence import extract
from virtio_bridge_host import recorded_shards


def longest_gap(host, window, *, include_edges=False, peers=None):
    start, stop = (round(value * 1_000_000) for value in window)
    ingress = sorted(
        at for key, at in host.items()
        if key[1] == SBC_IP and start <= at < stop and (peers is None or key[0] == peers[0])
    )
    egress = sorted({
        at for key, at in host.items()
        if key[0] == SBC_IP and start <= at < stop and (peers is None or key[1] == peers[1])
    })
    if include_edges:
        egress = [start, *egress, stop]
    result = None
    duration = 0
    for before, after in pairwise(egress):
        if after - before <= duration:
            continue
        incoming = bisect_left(ingress, after) - bisect_right(ingress, before)
        if incoming:
            duration = after - before
            result = {
                "start_epoch": before / 1_000_000,
                "end_epoch": after / 1_000_000,
                "duration_ms": duration / 1000,
                "ingress_packets_between_egress": incoming,
            }
            if include_edges:
                result["boundary_limited"] = before == start or after == stop
    return result


def sampler_overlap(path, start, stop):
    with path.open() as stream:
        samples = [json.loads(line) for line in stream]
    gaps = []
    for before, after in pairwise(samples):
        if before["ts_wall"] < stop and after["ts_wall"] > start:
            gaps.append({
                "start_epoch": before["ts_wall"],
                "end_epoch": after["ts_wall"],
                "wall_ms": round((after["ts_wall"] - before["ts_wall"]) * 1000, 3),
                "monotonic_ms": round((after["ts_mono"] - before["ts_mono"]) * 1000, 3),
            })
    return max(gaps, key=lambda gap: gap["wall_ms"], default=None)


def shard_gaps(packets, window, shards, *, include_edges=False):
    gaps = []
    for shard in shards:
        pair = shard["uac_ip"], shard["uas_ip"]
        gaps.append({
            **{name: shard[name] for name in ("index", "uac_ip", "uas_ip")},
            "directions": {
                direction: longest_gap(packets, window, include_edges=include_edges, peers=endpoints)
                for direction, endpoints in (("forward", pair), ("reverse", pair[::-1]))
            },
        })
    return gaps


def audit(root, *, include_edges=False):
    host, _, count = capture(root, "host")
    window, _, _ = verify_load(root, host)
    shards = recorded_shards(root)
    peers = {shard[key] for shard in shards for key in ("uac_ip", "uas_ip")}
    packets = extract(host, count, peers)
    gap = longest_gap(packets, window, include_edges=include_edges)
    report = {"host_window": window, "longest_egress_gap_with_ingress": gap}
    if gap is not None:
        interval = gap["start_epoch"], gap["end_epoch"]
        ng, log, _ = capture(root, "ng")
        report["completed_ng_overlapping"] = ng_commands(ng, log, overlap=interval)["completed_overlapping"]
        report["longest_sampler_interval_overlapping"] = sampler_overlap(root / "sampler.jsonl", *interval)
    if len(shards) > 1:
        report["shards"] = shard_gaps(packets, window, shards, include_edges=include_edges)
    return report


def worst_gap(report):
    gaps = [("", report["longest_egress_gap_with_ingress"])] + [
        (f" no shard {shard['index']} ({direction})", gap)
        for shard in report.get("shards", [])
        for direction, gap in shard["directions"].items()
    ]
    return max(
        ((scope, gap) for scope, gap in gaps if gap is not None),
        key=lambda item: item[1]["duration_ms"],
        default=("", None),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--max-gap-ms", type=float)
    options = parser.parse_args()
    try:
        report = audit(options.evidence, include_edges=options.max_gap_ms is not None)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2))
    scope, gap = worst_gap(report)
    if options.max_gap_ms is not None and gap is not None and gap["duration_ms"] > options.max_gap_ms:
        parser.exit(1, f"pausa de egresso{scope} de {gap['duration_ms']} ms excede {options.max_gap_ms} ms\n")


if __name__ == "__main__":
    main()
