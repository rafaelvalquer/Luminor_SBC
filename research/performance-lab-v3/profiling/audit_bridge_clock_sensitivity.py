"""Verifica a sensibilidade da cauda RTP a intervalos com mudança de relógio."""

import argparse
import json
from pathlib import Path
import sys

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB / "capacity"))
from audit_bridge_pause_drain import read_sample
from audit_guest_clock import inspect
from audit_g729_rtp_backlog import collect, p99


def summary(pairs):
    delays = [(finish[0] - entry[0]) * 1000 for entry, finish in pairs]
    return {
        "pairs": len(delays),
        "delay_above_5ms": sum(delay > 5 for delay in delays),
        "p99_ms": round(p99(delays), 3) if delays else None,
    }


def audit(run, recut):
    clock = inspect(run / "bridge", 0.25)
    result_path = run / "bridge" / "result.json"
    result, sample, capture, fingerprint, codec = read_sample(result_path, recut)
    if result["mode"] != "bridge" or codec != "PCMA":
        raise ValueError("A análise exige Bridge PCMA")
    peers = {
        row[role]: (row["index"], direction)
        for row in result["parameters"]["shards"]
        for direction, role in enumerate(("uac_ip", "uas_ip"))
    }
    p4 = result["p4"]
    by_set = {row["set_id"]: row for row in p4["daemons"]}
    routes = {index: by_set[p4["ingress_trunk_sets"][f"pbx_{index}"]] for index, _ in peers.values()}
    pools = {index: (row["port_min"], row["port_max"]) for index, row in routes.items()}
    manifest = (run / "bridge" / "manifest.sha256").read_text().splitlines()
    if f"{fingerprint}  {capture.name}" not in manifest:
        raise ValueError("Recorte RTP fora do manifesto")

    window = sample["payload_window_epoch"]
    pairs, ambiguous, inversions = collect(capture, window, peers, pools, payload_type=8)
    changes = [
        change for change in clock["changes"]
        if change["wall_before_epoch"] <= window[1] and window[0] <= change["wall_after_epoch"]
    ]
    intervals = [(row["wall_before_epoch"], row["wall_after_epoch"]) for row in changes]
    all_pairs = [pair for flow in pairs.values() for pair in flow]
    retained = [
        pair for pair in all_pairs
        if not any(start <= pair[1][0] and pair[0][0] <= end for start, end in intervals)
    ]
    if not all_pairs or not retained:
        raise ValueError("A exclusão impediu a análise de pares RTP")
    return {
        "scope": "offline_bridge_clock_sensitivity",
        "recut": recut,
        "capture_sha256": fingerprint,
        "result_sha256": clock["inputs_sha256"]["result.json"],
        "sampler_sha256": clock["inputs_sha256"]["sampler.jsonl"],
        "threshold_ms": clock["threshold_ms"],
        "intersecting_changes": changes,
        "ambiguous_keys_excluded": len(ambiguous),
        "inversions_excluded": inversions,
        "all": summary(all_pairs),
        "outside_clock_intervals": summary(retained),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("recut", type=int)
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.recut), indent=2, ensure_ascii=False))
