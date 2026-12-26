"""Ajusta Amdahl e USL a capacidades sustentadas em núcleos físicos."""

import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path
import statistics


def fit_capacity(observations):
    groups = defaultdict(list)
    for cores, capacity in observations:
        if cores < 1 or not math.isfinite(capacity) or capacity <= 0:
            raise ValueError("núcleos e capacidade precisam ser positivos")
        groups[cores].append(capacity)
    if 1 not in groups or len(groups) < 4:
        raise ValueError("use a baseline de 1 núcleo e pelo menos três tamanhos adicionais medidos")
    mean = {n: statistics.mean(values) for n, values in sorted(groups.items())}
    baseline = mean[1]
    rows = [(n - 1, n * (n - 1), n * baseline / value - 1)
            for n, value in mean.items() if n > 1]
    xx = sum(x * x for x, _, _ in rows)
    zz = sum(z * z for _, z, _ in rows)
    xz = sum(x * z for x, z, _ in rows)
    xy = sum(x * y for x, _, y in rows)
    zy = sum(z * y for _, z, y in rows)
    determinant = xx * zz - xz * xz
    a = (xy * zz - zy * xz) / determinant
    b = (zy * xx - xy * xz) / determinant
    candidates = [(max(0, xy / xx), 0), (0, max(0, zy / zz))]
    if a >= 0 and b >= 0:
        candidates.append((a, b))
    alpha, beta = min(candidates, key=lambda p: sum((y - p[0] * x - p[1] * z) ** 2 for x, z, y in rows))
    serial = min(1, max(0, xy / xx))

    def modeled(alpha, beta):
        points = []
        for n, measured in mean.items():
            estimate = n * baseline / (1 + alpha * (n - 1) + beta * n * (n - 1))
            points.append({"cores": n, "replicates": len(groups[n]), "measured": measured,
                           "speedup": measured / baseline, "efficiency": measured / (n * baseline),
                           "fitted": estimate, "residual": measured - estimate})
        return points

    return {"baseline_calls": baseline, "amdahl": {"serial": serial, "points": modeled(serial, 0)},
            "usl": {"alpha": alpha, "beta": beta, "points": modeled(alpha, beta)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path,
                        help="colunas physical_cores,calls_sustained,classification para uma única bancada")
    args = parser.parse_args()
    observations = []
    try:
        with args.csv.open(encoding="utf-8-sig", newline="") as stream:
            for row in csv.DictReader(stream):
                if row["classification"] != "PASS":
                    raise ValueError("o CSV inclui patamares sem qualificação")
                observations.append((int(row["physical_cores"]), float(row["calls_sustained"])))
        model = fit_capacity(observations)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(model, indent=2))


if __name__ == "__main__":
    main()
