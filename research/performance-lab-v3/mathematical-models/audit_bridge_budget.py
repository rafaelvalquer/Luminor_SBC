#!/usr/bin/env python3
"""Calcula CPU por pacote em uma janela sustentada de Bridge com um relay."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from system_sampler import summarize


def aligned_packets(samples, identity):
    if len(samples) < 2:
        raise ValueError("Janela sem amostras suficientes.")
    packets = []
    for sample in samples:
        relays = [(p["pid"], p["start_ticks"]) for p in sample.get("processes", []) if p["comm"] == "rtpengine"]
        if relays != [identity]:
            raise ValueError("Identidade RTPengine ausente ou alterada na janela.")
        total = (sample.get("ng") or {}).get("total") or {}
        value = total.get("relayedpackets")
        if type(value) is not int or value < 0:
            raise ValueError("Contador NG ausente ou inválido na janela de CPU.")
        packets.append(value)
    if any(a > b for a, b in zip(packets, packets[1:])) or packets[0] == packets[-1]:
        raise ValueError("Contador NG sem avanço válido na janela.")
    return packets[0], packets[-1]


def audit(directory):
    manifest = set((directory / "manifest.sha256").read_text().splitlines())
    inputs = {}
    for name in ("result.json", "sampler.jsonl"):
        with (directory / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if f"{digest}  {name}" not in manifest:
            raise ValueError(f"SHA-256 divergente: {name}.")
        inputs[name] = digest

    result = json.loads((directory / "result.json").read_bytes())
    if result.get("mode") != "bridge" or result.get("classification") != "PASS":
        raise ValueError("Use uma rodada Bridge com PASS funcional.")
    window = result["window"]
    start, end = window["start_epoch"], window["end_epoch"]
    sampler = directory / "sampler.jsonl"
    with sampler.open(encoding="utf-8") as stream:
        samples = [item for line in stream if line.strip() and
                   start <= (item := json.loads(line)).get("ts_wall", 0) <= end]
    original = result["system"]
    cpu = original["cpu"]
    (identity,) = map(tuple, cpu["process_pids"]["rtpengine"])
    first, last = aligned_packets(samples, identity)
    gaps = [b["ts_mono"] - a["ts_mono"] for a, b in zip(samples, samples[1:])]
    wall_s = samples[-1]["ts_mono"] - samples[0]["ts_mono"]
    if min(gaps) <= 0 or not 0.95 * (end - start) <= wall_s <= end - start:
        raise ValueError("Cobertura de CPU inválida na janela sustentada.")

    replay = summarize(sampler, cpu["cpus_sbc"], cpu["cpus_generator"], window_epoch=(start, end))
    if not replay["valid"] or replay["cpu"] != cpu or replay["ng_total_delta"] != original["ng_total_delta"]:
        raise ValueError("Replay CPU/NG diverge do resultado selado.")
    packets = last - first
    if (len(samples) != replay["window_samples"] or round(wall_s, 3) != cpu["allocated_wall_s"]
            or packets != replay["ng_total_delta"]["relayedpackets"]
            or replay["ng_total_delta"]["relayedpacketerrors"] != 0):
        raise ValueError("Os contadores NG sem erros devem cobrir a mesma janela da CPU.")

    return {
        "run_id": result["run_id"], "calls": result["parameters"]["target_calls"], "inputs_sha256": inputs,
        "samples": len(samples), "first_epoch": samples[0]["ts_wall"], "last_epoch": samples[-1]["ts_wall"],
        "wall_s": wall_s, "largest_gap_s": max(gaps), "rtpengine_identity": identity,
        "ng_counter_first": first, "ng_counter_last": last, "ng_packets": packets,
        "ng_packets_per_second": packets / wall_s,
        "cpu_s": {role: cpu[f"{role}_process_cpu_s"] for role in ("rtpengine", "opensips", "sbc")},
        "cpu_us_per_packet": {role: 1e6 * cpu[f"{role}_process_cpu_s"] / packets
                              for role in ("rtpengine", "opensips", "sbc")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.run), indent=2))


if __name__ == "__main__":
    main()
