#!/usr/bin/env python3
"""Resume o escalonamento das engines na janela Bridge e no atraso SIP observado."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from audit_virtio_sched_trace import analyze


def verify_roster(meta):
    engines = meta["engines"]
    if set(engines) != {"opensips", "rtpengine"} or len(engines["opensips"]) < 2:
        raise ValueError("Mapa sem a árvore de processos OpenSIPS e o RTPengine.")
    expected = {
        (role, process["local_pid"], task["local_tid"], task["start_ticks"], task["comm"])
        for role, processes in engines.items()
        for process in processes
        for task in process["tasks"]
    }
    observed = {(task["role"], task["process_pid"], task["local_tid"], task["start_ticks"], task["comm"])
                for task in meta["tasks"]}
    if len(observed) != len(meta["tasks"]) or observed != expected:
        raise ValueError("Mapa de TIDs não corresponde à árvore de processos registrada.")


def bounded_coverage(meta):
    offset, duration = meta["sampling_plan_s"]
    sampling = meta["sampling"]
    if (sampling["complete"] is not True
            or sampling["target_start_ns"] != sampling["armed_ns"] + round(offset * 1e9)
            or sampling["target_end_ns"] != sampling["tracing_on_ns"] + round(duration * 1e9)
            or not sampling["target_start_ns"] <= sampling["tracing_on_ns"] < sampling["target_end_ns"]
            <= meta["tracing_end_ns"]):
        raise ValueError("A execução não completou o plano da janela de escalonamento.")
    anchors = meta["anchors"]
    covered = ((Decimal(anchors[0]["wall_ns"]) + 5_000_000) / 1_000_000_000,
               (Decimal(anchors[-1]["wall_ns"]) - 5_000_000) / 1_000_000_000)
    if covered[0] >= covered[1]:
        raise ValueError("A janela limitada ficou sem cobertura de relógio.")
    return covered


def audit(run, setup=None):
    result = json.loads((run / "result.json").read_bytes())
    if result.get("bridge_engine_sched_diagnostic") is not True:
        raise ValueError("Rodada sem diagnóstico de escalonamento do Bridge.")
    meta = json.loads((run / "bridge-sched-meta.json").read_bytes())
    verify_roster(meta)
    bounds = result["window"]
    windows = {"sustained": (bounds["start_epoch"], bounds["end_epoch"])}
    outside = []
    covered = None
    if meta.get("sampling_plan_s") is not None:
        covered = bounded_coverage(meta)
        windows = {"trace_slice": covered}
    if setup:
        sip = json.loads(setup.read_bytes())
        if sip["run_id"] != result["run_id"] or sip["sip_capture_sha256"] != result["capture_file"]["sha256"]:
            raise ValueError("Replay SIP de outra rodada.")
        example = sip["worst_examples"][0]
        if example["trying_ms"]:
            start, stop = Decimal(str(example["at"])), Decimal(str(example["at"])) + Decimal(str(example["trying_ms"])) / 1000
            if covered is None or covered[0] <= start < stop <= covered[1]:
                windows["worst_first_trying"] = (start, stop)
            else:
                outside.append("worst_first_trying")
    reports = {}
    for name, (start, stop) in windows.items():
        with (run / "bridge-sched-trace.txt").open(encoding="utf-8") as trace:
            reports[name] = analyze(trace, meta, {"host_window_start": start, "host_window_end": stop})
    main_window = "trace_slice" if covered is not None else "sustained"
    observed_roles = {task["role"] for task in reports[main_window]["tasks"] if task["running"]["total_ns"] > 0}
    if observed_roles != set(meta["engines"]):
        raise ValueError("Falta atividade observada de uma engine na janela medida.")
    return {"run_id": result["run_id"], "bridge_classification": result["classification"],
            "sampling_plan_s": meta.get("sampling_plan_s"), "sampling": meta.get("sampling"),
            "outside_trace": outside, "windows": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("--sip-setup", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.trial, args.sip_setup), indent=2))


if __name__ == "__main__":
    main()
