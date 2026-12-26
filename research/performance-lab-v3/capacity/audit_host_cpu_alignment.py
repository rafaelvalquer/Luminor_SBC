#!/usr/bin/env python3
"""Alinha amostras do host Windows ao relógio de um sampler WSL."""

import argparse
from bisect import bisect_left
import hashlib
import json
import math
from pathlib import Path


COUNTERS = ("ProcessorFrequency", "PercentProcessorPerformance", "PercentProcessorTime", "PercentPrivilegedTime")


def offset_bounds(anchor):
    start, end = (anchor[key] / 1000 for key in ("start_epoch_ms", "end_epoch_ms"))
    if not 0 <= end - start <= 0.25:
        raise ValueError("Consulta de relógio WSL excedeu 250 ms ou recuou")
    guest = float(anchor["guest_epoch"])
    if not math.isfinite(guest):
        raise ValueError("Âncora WSL não finita")
    # Os timestamps do Windows foram truncados para milissegundos.
    return guest - end - 0.001, guest - start


def align(host, guest, *, window=None):
    expected = ["clock", *(["sample"] * (len(host) - 3)), "summary", "clock"]
    if [row["kind"] for row in host] != expected or len(host) < 5:
        raise ValueError("Trilha do host incompleta")
    before, after = host[0], host[-1]
    if before["phase"] != "before" or after["phase"] != "after":
        raise ValueError("Marcadores de relógio fora de ordem")
    early, late = map(offset_bounds, (before, after))
    if max(early[0], late[0]) - min(early[1], late[1]) > 0.02:
        raise ValueError("Diferença entre relógios mudou além dos limites de calibração")
    low, high = min(early[0], late[0]), max(early[1], late[1])
    offset = (low + high) / 2
    uncertainty = (high - low) / 2
    samples, summary = host[1:-2], host[-2]
    if (summary["count"] != len(samples) or not math.isfinite(summary["interval_ms"])
            or summary["interval_ms"] <= 0):
        raise ValueError("Contagem ou cadência da coleta divergente")
    cpu_cost, collection_wall = summary["collector_cpu_ms"], summary["collection_wall_ms"]
    if not math.isfinite(cpu_cost) or cpu_cost < 0 or not math.isfinite(collection_wall) or collection_wall <= 0:
        raise ValueError("Resumo de custo do coletor inválido")
    ids = {core["Name"] for core in samples[0]["cores"]}
    if len(ids) != summary["logical_processors"]:
        raise ValueError("Inventário de CPUs lógicas incompleto")
    centers = []
    durations = []
    for sample in samples:
        start, end = (sample[key] for key in ("start_epoch_ms", "end_epoch_ms"))
        mono = sample["monotonic_end_ms"] - sample["monotonic_start_ms"]
        if (not before["end_epoch_ms"] <= start <= end <= after["start_epoch_ms"] or not math.isfinite(mono)
                or mono < 0 or abs((end - start) - mono) > 20):
            raise ValueError("Consulta ou relógio Windows inconsistente")
        if not ids or len(sample["cores"]) != len(ids) or {c["Name"] for c in sample["cores"]} != ids:
            raise ValueError("Inventário de CPUs do host mudou ou contém duplicatas")
        if any(type(core[key]) not in (int, float) or not math.isfinite(core[key]) or core[key] < 0
               for core in sample["cores"] for key in COUNTERS):
            raise ValueError("Contador Windows indisponível ou inválido")
        elapsed_wall = start - samples[0]["start_epoch_ms"]
        elapsed_mono = sample["monotonic_start_ms"] - samples[0]["monotonic_start_ms"]
        if abs(elapsed_wall - elapsed_mono) > 20:
            raise ValueError("Desvio cumulativo no relógio Windows")
        centers.append((start + end) / 2000 + offset)
        durations.append(mono)

    for first, second in zip(samples, samples[1:]):
        wall = second["start_epoch_ms"] - first["start_epoch_ms"]
        mono = second["monotonic_start_ms"] - first["monotonic_start_ms"]
        if (first["end_epoch_ms"] > second["start_epoch_ms"]
                or first["monotonic_end_ms"] > second["monotonic_start_ms"]
                or not 0 < wall <= 2 * summary["interval_ms"] or abs(wall - mono) > 20):
            raise ValueError("Hiato ou desvio de relógio entre amostras do host")

    if window is None:
        start_epoch, end_epoch = centers[0], centers[-1]
    else:
        start_epoch, end_epoch = window
        if not (math.isfinite(start_epoch) and math.isfinite(end_epoch)
                and centers[0] + uncertainty <= start_epoch < end_epoch <= centers[-1] - uncertainty):
            raise ValueError("Consultas Windows não cobrem a janela sustentada")
    in_window = [row for row in guest if start_epoch <= row["ts_wall"] <= end_epoch]
    if len(in_window) < 2 or any("error" in row for row in in_window):
        raise ValueError("Janela comum sem amostras válidas do guest")
    if window is not None and (
        in_window[0]["ts_wall"] - start_epoch > 1.25 or end_epoch - in_window[-1]["ts_wall"] > 1.25
        or len(in_window) < math.floor(end_epoch - start_epoch) - 1
    ):
        raise ValueError("Sampler WSL não cobre a janela sustentada a 1 Hz")
    pairs = []
    for first, second in zip(in_window, in_window[1:]):
        wall = second["ts_wall"] - first["ts_wall"]
        mono = second["ts_mono"] - first["ts_mono"]
        if not 0 < mono <= 2.5 or abs(wall - mono) > 0.02:
            raise ValueError("Hiato ou desvio de relógio entre amostras do WSL")
    for row in in_window:
        epoch = row["ts_wall"]
        if abs((epoch - in_window[0]["ts_wall"]) - (row["ts_mono"] - in_window[0]["ts_mono"])) > 0.02:
            raise ValueError("Desvio cumulativo no relógio WSL")
        index = bisect_left(centers, epoch)
        nearest = min({max(0, index - 1), min(index, len(centers) - 1)}, key=lambda i: abs(centers[i] - epoch))
        distance = abs(centers[nearest] - epoch)
        bound_ms = 1000 * (distance + uncertainty) + durations[nearest] / 2
        if bound_ms > summary["interval_ms"]:
            raise ValueError("Amostra WSL sem proximidade temporal suficiente do host")
        pairs.append({"guest_epoch": epoch, "host_sample_index": nearest,
                      "host_midpoint_guest_epoch": centers[nearest], "query_alignment_bound_ms": bound_ms})
    return {
        "scope": "common_window_queries_only" if window is None else "sustained_window_queries_only",
        "guest_window_epoch": [start_epoch, end_epoch],
        "host_samples": len(samples), "host_cpus": len(ids),
        "host_query_max_ms": max(durations),
        "collector_cpu_ms": summary["collector_cpu_ms"],
        "collection_wall_ms": summary["collection_wall_ms"],
        "clock_offset_ms": 1000 * offset,
        "clock_uncertainty_ms": 1000 * uncertainty,
        "guest_samples_in_window": len(in_window),
        "unique_host_samples_aligned": len({p["host_sample_index"] for p in pairs}),
        "max_query_alignment_bound_ms": max(p["query_alignment_bound_ms"] for p in pairs),
        "pairs": pairs,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    parser.add_argument("guest", type=Path)
    parser.add_argument("--result", type=Path, help="result.json com a janela sustentada do ensaio")
    args = parser.parse_args()
    data = {role: getattr(args, role).read_bytes() for role in ("host", "guest")}
    try:
        host, guest = ([json.loads(line) for line in data[role].splitlines()] for role in ("host", "guest"))
        window = None
        if args.result:
            data["result"] = args.result.read_bytes()
            measured = json.loads(data["result"])["window"]
            window = (measured["start_epoch"], measured["end_epoch"])
        result = align(host, guest, window=window)
    except (ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"{exc}\n")
    result["input_sha256"] = {role: hashlib.sha256(content).hexdigest() for role, content in data.items()}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
