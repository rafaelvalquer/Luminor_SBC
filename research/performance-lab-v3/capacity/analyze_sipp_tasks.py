#!/usr/bin/env python3
"""Atribui CPU às threads SIPp que cobriram a janela sustentada."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from system_sampler import _sipp_role


def audit(directory):
    result = json.loads((directory / "result.json").read_bytes())
    bounds = result["window"]
    with (directory / "sampler.jsonl").open(encoding="utf-8") as stream:
        observations = [row for row in map(json.loads, stream)
                        if bounds["start_epoch"] <= row["ts_wall"] <= bounds["end_epoch"]]
    if len(observations) < 2 or any(not row.get("sipp_tasks") for row in observations):
        raise ValueError("amostragem por thread indisponível ou incompleta na janela")
    first, last = observations[0], observations[-1]
    elapsed = last["ts_mono"] - first["ts_mono"]
    if elapsed <= 0:
        raise ValueError("janela monotônica inválida")
    if set(first["sipp_tasks"]) != set(last["sipp_tasks"]):
        raise ValueError("conjunto de processos SIPp mudou na janela")
    rates = []
    for process in last["processes"]:
        pid = process["pid"]
        key = f"{pid}-{process['start_ticks']}"
        if key not in last["sipp_tasks"]:
            continue
        start = {(row["tid"], row["start_ticks"]): row for row in first["sipp_tasks"][key]}
        stop = {(row["tid"], row["start_ticks"]): row for row in last["sipp_tasks"][key]}
        if not start or set(start) != set(stop):
            raise ValueError(f"identidades de thread do SIPp {pid} divergentes nas bordas")
        tasks = []
        for task in sorted(stop):
            before, after = start[task], stop[task]
            cpu = after["cpu_ns"] - before["cpu_ns"]
            delay = after["run_queue_ns"] - before["run_queue_ns"]
            if cpu < 0 or delay < 0 or before["cpus_allowed_list"] != after["cpus_allowed_list"]:
                raise ValueError(f"contadores ou afinidade da thread {task[0]} incompatíveis")
            tasks.append({"tid": task[0], "leader": task[0] == pid,
                          "affinity": after["cpus_allowed_list"],
                          "cpu_core_avg_pct": round(100 * cpu / elapsed / 1e9, 3),
                          "run_queue_ms": round(delay / 1e6, 3)})
        rates.append({"pid": pid, "role": _sipp_role(process["cmdline"]), "tasks": tasks})
    return {"elapsed_s": round(elapsed, 3), "samples": len(observations), "processes": rates}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.directory), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Evidência SIPp por thread inválida: {exc}\n")


if __name__ == "__main__":
    main()
