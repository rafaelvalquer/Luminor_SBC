#!/usr/bin/env python3
"""Audita a confirmação P1 do cenário F com três blocos ABBA."""

import argparse
import json
from pathlib import Path
import sys

from bridge_bracket import PLAN, inspect
from analyze_fp_a2b_pairs import paired_interval

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from analyze_ng_capture import ng_commands, verified_files

ORDER = ("control", "f", "f", "control")
CALLS = 1000
BLOCKS = [[ORDER[0], ORDER[1]], [ORDER[2], ORDER[3]]] * 3


def round_directory(root, run_id):
    directory = root / run_id
    nested = directory / "bridge"
    return nested if nested.is_dir() else directory


def inspect_observed_round(root, run_id, arm):
    directory = round_directory(root, run_id)
    entry = inspect(directory, CALLS, scenario=arm)
    if entry["status"] != "PASS_EXPLORATORIO":
        return entry
    try:
        if directory.name != "bridge":
            raise ValueError("captura NG simultânea indisponível")
        ng = directory.parent / "ng"
        verified_files(ng)
        report = ng_commands(ng / "ng.pcap", (ng / "tcpdump.log").read_text(encoding="utf-8"))
        deletes = report["commands"]["delete"]
        if (report["orphan_reply_cookies"] or deletes.get("ok") != deletes["requests"]
                or deletes["ok"] < entry["metrics"]["successful_calls"]):
            raise ValueError("Cobertura dos DELETEs não demonstrada.")
        entry["ng_delete_replies"] = deletes["ok"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        entry["reasons"].append(f"Evidência NG inválida: {error}")
        entry["status"] = "REVISAR"
    return entry


def comparison_identity(result):
    module = result.get("opensips_rtpengine_module", {}).get("sha256")
    config = result.get("config_sha256")
    environment = result.get("environment", {})
    system = tuple(environment.get(key) for key in ("hostname", "kernel", "cpu_model"))
    if not module or not config or not all(system) or not result.get("parameters", {}).get("sipp_no_stdin"):
        raise ValueError("Proveniência do módulo, configuração, ambiente ou -nostdin indisponível.")
    return result["hashes_inputs"], config, module, system


def audit(root):
    plan = json.loads((root / "plan.json").read_bytes())
    if (plan.get("finalist") != "f" or plan.get("calls") != CALLS or plan.get("blocks") != BLOCKS
            or any(plan.get(name) != PLAN[name] for name in
                   ("caps", "window", "sbc_cpus", "gen_cpus", "support_cpu", "rtp_samples"))):
        raise ValueError("Plano divergente da confirmação de F.")
    provenance, previous_end = None, ""
    paired, results = [], []
    for pair_no, order in enumerate(BLOCKS, 1):
        pair = {}
        for arm in order:
            run_id = f"block{pair_no}-{arm}"
            directory = round_directory(root, run_id)
            entry = inspect_observed_round(root, run_id, arm)
            entry["run_id"] = run_id
            results.append(entry)
            if entry["status"] != "PASS_EXPLORATORIO":
                continue
            run = json.loads((directory / "result.json").read_bytes())
            started, ended = run.get("started_utc", ""), run.get("ended_utc", "")
            if run.get("run_id") != run_id or not previous_end < started < ended:
                entry["reasons"].append("Ordem ou identidade de rodada divergente.")
            previous_end = max(previous_end, ended)
            try:
                identity = comparison_identity(run)
                if provenance is None:
                    provenance = identity
                if identity != provenance:
                    entry["reasons"].append("Build, configuração ou ambiente diverge da campanha.")
            except ValueError as error:
                entry["reasons"].append(str(error))
            if entry["reasons"]:
                entry["status"] = "REVISAR"
            else:
                pair[arm] = entry["cpu_single_core_pct"]
        if pair.keys() == {"control", "f"} and pair["control"] > 0:
            paired.append({"pair": pair_no, "delta_pct": 100 * (pair["f"] / pair["control"] - 1)})
    by_number = {entry["pair"]: entry["delta_pct"] for entry in paired}
    complete_blocks = [
        {"block": start // 2 + 1, "delta_pct": (by_number[start] + by_number[start + 1]) / 2}
        for start in range(1, len(BLOCKS) + 1, 2) if {start, start + 1} <= by_number.keys()
    ]
    summary = {"status": "INCONCLUSIVE", "eligible_pairs": len(paired),
               "paired_delta_pct": paired, "complete_blocks": complete_blocks, "rounds": results}
    if len(paired) == 6:
        repetitions = [block["delta_pct"] for block in complete_blocks]
        mean, low, high = paired_interval(repetitions)
        summary.update(block_delta_pct=repetitions, mean_delta_pct=mean, ci95_pct=[low, high])
        summary["status"] = "PASS_GAIN_GATE" if mean <= -5 and high < 0 else "NO_CONFIRMED_GAIN"
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        summary = audit(args.output)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"ABBA inválido: {error}\n")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if summary["status"] == "PASS_GAIN_GATE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
