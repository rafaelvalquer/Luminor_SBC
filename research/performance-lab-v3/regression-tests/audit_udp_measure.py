#!/usr/bin/env python3
"""Concilia o inventário e os deltas pareados do canário UDP P6."""

import argparse
import csv
import gzip
from itertools import groupby, permutations
import json
from math import ceil
from pathlib import Path
from statistics import median


VARIANTS = ("naive", "fastpath-mmsg", "fastpath-uring")
ORDER = tuple((rep, variant) for rep, triplet in enumerate(permutations(VARIANTS)) for variant in triplet)
METRICS = ("cpu_ns_per_datagram", "latency_p50_us", "latency_p95_us", "latency_p99_us")


def read_csv(path):
    with path.open(newline="", encoding="utf-8") as data:
        return list(csv.DictReader(data))


def arm_key(row):
    return int(row["rep"]), row["impl"]


def check_order(rows):
    if tuple(map(arm_key, rows)) != ORDER:
        raise ValueError("série incompleta ou fora das seis permutações")


def source_gate(row, expected, period_us):
    exact = ("expected", "forwarded", "ingress_sent", "sink_received")
    zeros = ("ingress_unsent", "egress_unsent", "ingress_invalid", "sink_invalid", "ingress_unobserved",
             "egress_unobserved", "ingress_duplicates", "sink_duplicates")
    return (all(int(row[key]) == expected for key in exact)
            and all(int(row[key]) == 0 for key in zeros)
            and float(row["sink_drain_us"]) <= period_us
            and max(float(row[f"max_late_sender{i}_us"]) for i in range(4)) <= period_us / 8)


def audit_arm(row, samples, expected, period_us):
    delays = []
    first_tx_ns = earliest_tx_ns = last_rx_ns = None
    missing = 0
    for ordinal, sample in enumerate(samples):
        if int(sample["ordinal"]) != ordinal:
            raise ValueError(f"ordinal inesperado no braço {arm_key(row)}")
        tx_ns, rx_ns = int(sample["tx_ns"]), int(sample["rx_ns"])
        if ordinal == 0:
            first_tx_ns = earliest_tx_ns = tx_ns
        earliest_tx_ns = min(earliest_tx_ns, tx_ns)
        last_rx_ns = max(last_rx_ns or 0, rx_ns)
        if not tx_ns or rx_ns < tx_ns:
            missing += 1
        else:
            delays.append(rx_ns - tx_ns)
    if len(delays) + missing != expected or missing != int(row["timing_errors"]):
        raise ValueError(f"inventário de timestamps divergente no braço {arm_key(row)}")
    result = {"rep": int(row["rep"]), "impl": row["impl"], "samples": len(delays), "gate": row["gate"]}
    if row["gate"] != "PASS":
        if row["process_cpu_ns"] or row["completion_wall_ns"]:
            raise ValueError(f"métricas presentes em braço reprovado {arm_key(row)}")
        return result
    if (missing or not source_gate(row, expected, period_us) or first_tx_ns != earliest_tx_ns
            or int(row["completion_wall_ns"]) != last_rx_ns - first_tx_ns or int(row["process_cpu_ns"]) <= 0):
        raise ValueError(f"gate aprovado sem evidência coerente no braço {arm_key(row)}")
    delays.sort()
    result["cpu_ns_per_datagram"] = int(row["process_cpu_ns"]) / expected
    result["completion_wall_ms"] = int(row["completion_wall_ns"]) / 1e6
    for pct in (50, 95, 99):
        result[f"latency_p{pct}_us"] = delays[ceil(pct * expected / 100) - 1] / 1000
    return result


def occupancy(samples, run):
    start, stop, rc = run
    left = max((i for i, (at, _) in enumerate(samples) if at <= start), default=-1)
    right = next((i for i, (at, _) in enumerate(samples) if at >= stop), -1)
    covered = samples[left:right + 1] if 0 <= left < right else []
    gap = max((following[0] - previous[0] for previous, following in zip(covered, covered[1:])), default=None)
    processes = sorted({proc for _, found in covered for proc in found.split(",") if proc})
    return {"samples": len(covered), "max_sample_gap_s": gap, "monitored_processes": processes,
            "eligible": rc == 0 and gap is not None and gap <= 2.5 and not processes}


def comparisons(arms):
    keyed = {(arm["rep"], arm["impl"]): arm for arm in arms}
    values = {}
    for variant in VARIANTS[1:]:
        values[variant] = {}
        for metric in METRICS:
            deltas = [keyed[rep, variant][metric] - keyed[rep, "naive"][metric] for rep in range(6)]
            values[variant][metric] = {"median": median(deltas), "min": min(deltas), "max": max(deltas)}
    return values


def audit(root, functional=False):
    windows = {}
    for line in (root / "windows.log").read_text(encoding="utf-8").splitlines():
        name, start, stop, rc = line.split()
        windows[name] = float(start), float(stop), int(rc)
    blocks = ("block1",) if functional else ("block1", "block2")
    edges = [at for label in ("control", *blocks) for at in windows[label][:2]]
    if any(first >= second for first, second in zip(edges, edges[1:])):
        raise ValueError("janelas do controle e dos blocos fora de ordem")
    samples = []
    for line in (root / "occupancy.log").read_text(encoding="utf-8").splitlines():
        at, _, found = line.partition(" ")
        samples.append((float(at), found))
    if any(previous[0] >= following[0] for previous, following in zip(samples, samples[1:])):
        raise ValueError("amostragem de ocupação fora de ordem")
    control = read_csv(root / "control.stdout")
    check_order(control)
    expected = int(control[0]["expected"])
    offer_s = float(control[0]["offer_seconds"])
    if expected <= 0 or expected % 128 or offer_s <= 0:
        raise ValueError("oferta nominal incompatível com quatro produtores de 32 datagramas")
    period_us = offer_s / (expected / 128) * 1e6
    control_pass = all(
        row["gate"] == "PASS" and float(row["offer_seconds"]) == offer_s
        and source_gate(row, expected, period_us) for row in control)
    control_ok = not functional and control_pass and occupancy(samples, windows["control"])["eligible"]
    output = {"datagrams_per_arm": expected, "offer_seconds": offer_s,
              "scope": "functional" if functional else "comparison", "control_pass": control_pass,
              "control_eligible": control_ok, "blocks": {}}
    for label in blocks:
        rows = read_csv(root / f"{label}.stdout")
        check_order(rows)
        with gzip.open(root / f"{label}-samples.csv.gz", "rt", newline="", encoding="utf-8") as data:
            groups = groupby(csv.DictReader(data), key=arm_key)
            arms = []
            for row, (key, packets) in zip(rows, groups, strict=True):
                if key != arm_key(row) or float(row["offer_seconds"]) != offer_s:
                    raise ValueError(f"carga ou ordem divergente em {label} / {key}")
                arms.append(audit_arm(row, packets, expected, period_us))
        observed = occupancy(samples, windows[label])
        eligible = control_ok and observed["eligible"] and all(arm["gate"] == "PASS" for arm in arms)
        if functional:
            arms = [{key: arm[key] for key in ("rep", "impl", "samples", "gate")} for arm in arms]
        output["blocks"][label] = {"eligible": eligible, "occupancy": observed, "arms": arms}
        if eligible:
            output["blocks"][label]["variant_minus_naive"] = comparisons(arms)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--functional", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(args.evidence, args.functional), indent=2))
