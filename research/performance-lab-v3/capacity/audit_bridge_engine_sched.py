#!/usr/bin/env python3
"""Resume o escalonamento das engines na janela Bridge e no atraso SIP observado."""

import argparse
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


def audit(run, setup=None):
    result = json.loads((run / "result.json").read_bytes())
    if result.get("bridge_engine_sched_diagnostic") is not True:
        raise ValueError("Rodada sem diagnóstico de escalonamento do Bridge.")
    meta = json.loads((run / "bridge-sched-meta.json").read_bytes())
    verify_roster(meta)
    bounds = result["window"]
    windows = {"sustained": (bounds["start_epoch"], bounds["end_epoch"])}
    if setup:
        sip = json.loads(setup.read_bytes())
        if sip["run_id"] != result["run_id"] or sip["sip_capture_sha256"] != result["capture_file"]["sha256"]:
            raise ValueError("Replay SIP de outra rodada.")
        example = sip["worst_examples"][0]
        if example["trying_ms"]:
            windows["worst_first_trying"] = (example["at"], example["at"] + example["trying_ms"] / 1000)
    reports = {}
    for name, (start, stop) in windows.items():
        with (run / "bridge-sched-trace.txt").open(encoding="utf-8") as trace:
            reports[name] = analyze(trace, meta, {"host_window_start": start, "host_window_end": stop})
    observed_roles = {task["role"] for task in reports["sustained"]["tasks"] if task["running"]["total_ns"] > 0}
    if observed_roles != set(meta["engines"]):
        raise ValueError("Falta atividade observada de uma engine na janela sustentada.")
    return {"run_id": result["run_id"], "bridge_classification": result["classification"], "windows": reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("--sip-setup", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.trial, args.sip_setup), indent=2))


if __name__ == "__main__":
    main()
