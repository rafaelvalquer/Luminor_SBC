#!/usr/bin/env python3
"""Audita um bloco ABBA c1000 de limites de lote sem interposição."""

import argparse
import hashlib
import json
from pathlib import Path

from audit_epoll_observer_bridge import audit_round


ORDER = (("size128-a", 128), ("size16-a", 16), ("size16-b", 16), ("size128-b", 128))


def identity(result):
    topology = result["rtpengine_topology"]
    arguments = [arg for arg in topology["sustained"]["argv"] if not arg.startswith("--poller-size=")]
    environment = tuple(result["environment"][key] for key in ("hostname", "kernel", "cpu_model"))
    return (result["hashes_inputs"], result["config_sha256"],
            result["opensips_rtpengine_module"]["sha256"], result["parameters"],
            set(topology["loaded_libraries"]), arguments, environment)


def audit(root):
    rounds, errors = {}, {}
    reference, previous_end = None, ""
    for arm, size in ORDER:
        try:
            directory = root / arm
            result, entry = audit_round(directory, size, 1000, observed=False)
            if result["run_id"] != arm or not previous_end < result["started_utc"] < result["ended_utc"]:
                raise ValueError("Ordem ou identidade da rodada divergente.")
            previous_end = result["ended_utc"]
            provenance = identity(result)
            if reference is None:
                reference = provenance
            if provenance != reference:
                raise ValueError("Entradas, configuração ou ambiente divergentes.")
            entry["size"] = size
            entry["result_sha256"] = hashlib.sha256((directory / "bridge/result.json").read_bytes()).hexdigest()
            rounds[arm] = entry
        except (OSError, ValueError, KeyError, TypeError) as exc:
            errors[arm] = str(exc)

    pairs = []
    for label in ("a", "b"):
        control, candidate = f"size128-{label}", f"size16-{label}"
        if control not in rounds or candidate not in rounds:
            continue
        a, b = rounds[control], rounds[candidate]
        pairs.append({
            "pair": label,
            "cpu_delta_pct": 100 * (b["cpu_single_core_pct"] / a["cpu_single_core_pct"] - 1),
            "rtp_p99_delta_ms": b["rtp_internal_p99_max_ms"] - a["rtp_internal_p99_max_ms"],
            "sip_p99_delta_ms": b["metrics"]["setup_p99_ms"] - a["metrics"]["setup_p99_ms"],
        })
    report = {"status": "PASS_EXPLORATORIO" if len(pairs) == 2 else "INCONCLUSIVE",
              "rounds": rounds, "errors": errors, "pairs": pairs}
    if len(pairs) == 2:
        baseline = rounds["size128-a"]["cpu_single_core_pct"]
        report["control_cpu_delta_pct"] = 100 * (rounds["size128-b"]["cpu_single_core_pct"] / baseline - 1)
        report["block_cpu_delta_pct"] = sum(pair["cpu_delta_pct"] for pair in pairs) / 2
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    report = audit(args.root)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    raise SystemExit(int(report["status"] != "PASS_EXPLORATORIO"))
