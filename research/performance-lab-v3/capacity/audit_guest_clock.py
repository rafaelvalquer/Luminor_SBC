#!/usr/bin/env python3
"""Registra mudanças de offset entre os relógios de parede e monotônico do guest."""

import argparse
from hashlib import file_digest
import json
import math
from pathlib import Path


def offset_changes(samples, threshold_ms):
    if not math.isfinite(threshold_ms) or threshold_ms <= 0:
        raise ValueError("limiar de diagnóstico inválido")
    if len(samples) < 2 or not all(math.isfinite(value) for sample in samples for value in sample):
        raise ValueError("amostras de relógio ausentes ou inválidas")

    intervals = []
    for (wall_before, mono_before), (wall_after, mono_after) in zip(samples, samples[1:]):
        monotonic_s = mono_after - mono_before
        if monotonic_s <= 0:
            raise ValueError("relógio monotônico fora de ordem")
        offset_ms = 1000 * ((wall_after - wall_before) - monotonic_s)
        intervals.append((wall_before, wall_after, monotonic_s, offset_ms))

    changes = []
    for index, (before, after, monotonic_s, offset_ms) in enumerate(intervals):
        if abs(offset_ms) < threshold_ms:
            continue
        following = intervals[index + 1][3] if index + 1 < len(intervals) else None
        changes.append({
            "wall_before_epoch": before, "wall_after_epoch": after,
            "monotonic_interval_s": round(monotonic_s, 6),
            "offset_change_ms": round(offset_ms, 4),
            "stable_at_next_anchor": None if following is None else abs(following) < threshold_ms,
        })
    return changes


def inspect(directory, threshold_ms):
    manifest = set((directory / "manifest.sha256").read_text().splitlines())
    hashes = {}
    for name in ("result.json", "sampler.jsonl"):
        with (directory / name).open("rb") as source:
            digest = file_digest(source, "sha256").hexdigest()
        if f"{digest}  {name}" not in manifest:
            raise ValueError(f"SHA-256 divergente: {name}")
        hashes[name] = digest
    result = json.loads((directory / "result.json").read_bytes())
    window = result["window"]
    first, last = window["start_epoch"], window["end_epoch"]
    with (directory / "sampler.jsonl").open(encoding="utf-8") as source:
        samples = [(item["ts_wall"], item["ts_mono"]) for line in source if line.strip()
                   and first <= (item := json.loads(line))["ts_wall"] <= last]
    changes = offset_changes(samples, threshold_ms)
    captures = []
    for index, capture in enumerate(result.get("rtp_samples", ()), 1):
        start, end = capture.get("start_epoch"), capture.get("end_epoch")
        if start is not None and end is not None:
            overlaps = [number for number, change in enumerate(changes, 1)
                        if change["wall_before_epoch"] <= end and start <= change["wall_after_epoch"]]
            captures.append({"sample": index, "possible_offset_change_overlap": overlaps})
    return {"scope": "guest_clock_offset_diagnostic_only", "run": str(directory.parent),
            "threshold_ms": threshold_ms, "samples": len(samples), "inputs_sha256": hashes,
            "changes": changes, "rtp_sample_intersections": captures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, nargs="+", help="diretórios bridge com amostragem e manifesto")
    parser.add_argument("--threshold-ms", type=float, default=0.25)
    args = parser.parse_args()
    try:
        report = [inspect(directory, args.threshold_ms) for directory in args.runs]
    except (KeyError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
