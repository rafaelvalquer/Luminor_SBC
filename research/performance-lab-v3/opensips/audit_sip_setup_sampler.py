#!/usr/bin/env python3
"""Alinha a amostragem de CPU ao intervalo SIP de espera pelo primeiro 100."""

import argparse
from collections import Counter
import json
from pathlib import Path

from audit_sip_setup import sha256


ENGINES = {"opensips", "rtpengine"}
UDP_FIELDS = ("InDatagrams", "InErrors", "RcvbufErrors", "SndbufErrors")


def engines(sample):
    if sample.get("process_scope") != "pid_start_ticks_tree_session":
        raise ValueError("Amostra sem escopo PID/start_ticks da rodada")
    processes = [p for p in sample["processes"] if p["comm"] in ENGINES]
    identities = {(p["comm"], p["pid"], p["start_ticks"]) for p in processes}
    roots = {(p["comm"], p["scope_root_pid"], p["scope_root_start_ticks"]) for p in processes}
    if len(identities) != len(processes) or not roots <= identities or len(roots) != len(ENGINES):
        raise ValueError("Árvores de processo ausentes ou ambíguas")
    return {(p["comm"], p["pid"], p["start_ticks"]): p["cpu_ticks"] for p in processes}


def deltas(old, new):
    if old.keys() != new.keys():
        raise ValueError("Identidades ou contadores mudaram no intervalo")
    changes = {key: new[key] - value for key, value in old.items()}
    if any(value < 0 for value in changes.values()):
        raise ValueError("Contador monotônico recuou no intervalo")
    return changes


def cpu_busy(old, new, cpus):
    busy = {}
    for cpu in cpus:
        limits = zip(old["cpu_selected"][cpu][:8], new["cpu_selected"][cpu][:8], strict=True)
        fields = [b - a for a, b in limits]
        total = sum(fields)
        if total <= 0 or len(fields) != 8 or any(value < 0 for value in fields):
            raise ValueError(f"Contadores inconsistentes na CPU {cpu}")
        busy[cpu] = round(100 * (total - fields[3] - fields[4]) / total, 3)
    return busy


def interval(prev, cur, start, stop, cpus):
    wall_start, wall_stop = prev["ts_wall"], cur["ts_wall"]
    monotonic_elapsed = cur["ts_mono"] - prev["ts_mono"]
    if not 0 < monotonic_elapsed <= 2.5 or abs((wall_stop - wall_start) - monotonic_elapsed) > 0.02:
        raise ValueError("Amostras com hiato ou desvio de relógio")
    ticks = deltas(engines(prev), engines(cur))
    totals = Counter()
    for identity, value in ticks.items():
        totals[identity[0]] += value
    if set(totals) != ENGINES:
        raise ValueError("Telemetria de engine ausente")
    hottest = max((identity for identity in ticks if identity[0] == "opensips"), key=ticks.__getitem__)
    return {
        "epoch": [wall_start, wall_stop],
        "overlap_ms": round(1000 * (min(wall_stop, stop) - max(wall_start, start)), 3),
        "duration_ms": round(1000 * monotonic_elapsed, 3),
        "engine_cpu_ticks": dict(totals),
        "hottest_opensips": {"pid": hottest[1], "start_ticks": hottest[2], "cpu_ticks": ticks[hottest]},
        "sbc_cpu_busy_pct": cpu_busy(prev, cur, cpus),
        "udp_delta": deltas({key: prev["udp"][key] for key in UDP_FIELDS},
                            {key: cur["udp"][key] for key in UDP_FIELDS}),
    }


def audit(run, setup):
    result = json.loads((run / "result.json").read_bytes())
    replay = json.loads(setup.read_bytes())
    if (replay["run_id"] != result["run_id"]
            or replay["sip_capture_sha256"] != result["capture_file"]["sha256"]):
        raise ValueError("O replay SIP e o resultado de carga são de rodadas distintas")
    example = replay["worst_examples"][0]
    if not example["trying_ms"] or example["trying_ms"] > example["setup"]:
        raise ValueError("A pior chamada não tem primeiro 100 identificado")
    start, stop = example["at"], example["at"] + example["trying_ms"] / 1000
    cpus = [str(cpu) for cpu in result["parameters"]["sbc_cpus"]]
    sampler = run / "sampler.jsonl"
    with sampler.open(encoding="utf-8") as stream:
        samples = [json.loads(line) for line in stream]
    if not samples[0]["ts_wall"] <= start < stop <= samples[-1]["ts_wall"] or any(
        b["ts_wall"] <= a["ts_wall"] for a, b in zip(samples, samples[1:])
    ):
        raise ValueError("Janela SIP sem cobertura temporal ordenada")
    periods = [interval(a, b, start, stop, cpus) for a, b in zip(samples, samples[1:])
               if a["ts_wall"] < stop and start < b["ts_wall"]]
    return {"scope": "intervalos completos do sampler sem ratear contadores pela sobreposição",
            "run_id": result["run_id"], "sampler_sha256": sha256(sampler), "setup_sha256": sha256(setup),
            "first_invite_frame": example["frames"][0], "first_trying_window": [start, stop], "intervals": periods}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("setup", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.setup), indent=2))


if __name__ == "__main__":
    main()
