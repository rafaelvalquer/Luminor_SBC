#!/usr/bin/env python3
"""Reexecute o orçamento CPU/NG e compare as ordens da fronteira Bridge."""

import argparse
from bisect import bisect_left, bisect_right
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys

from audit_bridge_budget import audit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "capacity"))
from bridge_bracket import audit_pair, comparison_identity


TARGETS = (1125, 1250)
PROFILE_KEYS = (
    "caps", "window_s", "settle_s", "mode_spec", "sbc_cpus", "gen_cpus", "uac_cpus", "uas_cpus",
    "sipp_no_stdin", "shard_count", "capture", "rtp_capture", "rtp_sample_seconds", "rtp_sample_count",
    "tcpdump_cpu", "opensips_shm_mib",
)
MONITOR_GAP_S = 2


def check_manifest(path):
    manifest = path / "pair-evidence.sha256"
    required = {"status", "pair.json", "plan.txt", "occupancy.log", "preflight.log", "postflight.log", "inputs.sha256"}
    required.update(f"c{target}/bridge/{name}" for target in TARGETS
                    for name in ("manifest.sha256", "result.json", "sampler.jsonl"))
    data = manifest.read_bytes()
    entries = set()
    for line in data.decode().splitlines():
        _, marker, name = line.partition("  ")
        entry = Path(name)
        if not marker or entry.is_absolute() or ".." in entry.parts or entry.as_posix() in entries:
            raise ValueError(f"{path}: entrada de manifesto inválida ou duplicada")
        entries.add(entry.as_posix())
    if required - entries:
        raise ValueError(f"{path}: arquivos usados na comparação ficaram fora do manifesto")
    subprocess.run(["sha256sum", "--check", "--strict", "--quiet", manifest.name], cwd=path, check=True)
    return hashlib.sha256(data).hexdigest()


def check_coverage(times, start, end):
    first = bisect_right(times, start) - 1
    last = min(bisect_left(times, end), len(times) - 1)
    if (first < 0 or start - times[first] > MONITOR_GAP_S or end - times[last] > MONITOR_GAP_S
            or any(b - a > MONITOR_GAP_S for a, b in zip(times[first:last], times[first + 1:last + 1]))):
        raise ValueError("Cobertura temporal insuficiente no monitor de ocupação.")


def read_pair(path):
    manifest_sha256 = check_manifest(path)
    status = (path / "status").read_text().strip()
    report = json.loads((path / "pair.json").read_bytes())
    if (status != "PAR_EXPLORATORIO" or report["status"] != status or report["reasons"]
            or [item["target"] for item in report["rounds"]] != list(TARGETS)):
        raise ValueError(f"{path}: par fora dos gates da fronteira")
    directories = [path / f"c{target}" / "bridge" for target in TARGETS]
    replay = audit_pair(*directories, TARGETS)
    if replay != report:
        raise ValueError(f"{path}: replay de elegibilidade diverge do par selado")
    if any((path / name).read_text().strip() for name in ("preflight.log", "postflight.log")):
        raise ValueError(f"{path}: pré-teste ou pós-teste registrou concorrência")
    observations = [line.split() for line in (path / "occupancy.log").read_text().splitlines()]
    if len(observations) < 2 or any(len(sample) != 1 for sample in observations):
        raise ValueError(f"{path}: série de ocupação incompleta ou com concorrência")
    times = [float(sample[0]) for sample in observations]
    if any(not math.isfinite(value) for value in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError(f"{path}: relógio da série de ocupação inválido")

    arms, identities = [], []
    for target, directory in zip(TARGETS, directories, strict=True):
        result = json.loads((directory / "result.json").read_bytes())
        budget = audit(directory)
        if budget["calls"] != target:
            raise ValueError(f"{directory}: patamar diferente do planejado")
        start, end = (datetime.fromisoformat(result[key]) for key in ("started_utc", "ended_utc"))
        if start.tzinfo is None or end.tzinfo is None or start >= end:
            raise ValueError(f"{directory}: intervalo de execução inválido")
        if not start.timestamp() <= budget["first_epoch"] < budget["last_epoch"] <= end.timestamp():
            raise ValueError(f"{directory}: janela CPU/NG fora do intervalo de execução")
        parameters = result["parameters"]
        argv = result["rtpengine_topology"]["startup"]["argv"]
        identities.append((comparison_identity(result), argv, {key: parameters[key] for key in PROFILE_KEYS}))
        arms.append({"target": target, "start": start, "end": end,
                     "result_sha256": budget["inputs_sha256"]["result.json"],
                     "sampler_sha256": budget["inputs_sha256"]["sampler.jsonl"],
                     "samples": budget["samples"], "ng_packets": budget["ng_packets"],
                     "cpu_us_per_packet": budget["cpu_us_per_packet"],
                     "successful_calls": result["metrics_row"]["successful_calls"]})
    first, second = sorted(arms, key=lambda arm: arm["start"])
    start, middle, restart, end = first["start"], first["end"], second["start"], second["end"]
    if middle > restart or identities[0] != identities[1]:
        raise ValueError(f"{path}: intervalos ou proveniência divergentes")
    check_coverage(times, start.timestamp(), end.timestamp())
    plan = set((path / "plan.txt").read_text().splitlines())
    order = [first["target"], second["target"]]
    if {f"first=c{order[0]}", f"second=c{order[1]}"} - plan:
        raise ValueError(f"{path}: ordem efetiva diverge do plano")
    cost_low, cost_high = (arm["cpu_us_per_packet"]["rtpengine"] for arm in arms)
    if any(not math.isfinite(cost) or cost <= 0 for cost in (cost_low, cost_high)):
        raise ValueError(f"{path}: custo de CPU inválido")
    inputs = {}
    for line in (path / "inputs.sha256").read_text().splitlines():
        digest, source = line.split(maxsplit=1)
        name = Path(source).name
        if not digest or name in inputs:
            raise ValueError(f"{path}: manifesto de insumos inválido")
        inputs[name] = digest
    if set(inputs) != {"SHA256SUMS", "run_local_bridge_pair.sh", "run_local_bridge_diagnostic.sh",
                       "bridge_bracket.py", "experiment.py"}:
        raise ValueError(f"{path}: proveniência do executor e do runtime incompleta")
    return ({"path": str(path), "manifest_sha256": manifest_sha256,
             "order": order, "start": start, "end": end, "arms": arms, "occupancy_samples": len(times),
             "log_ratio": math.log(cost_high / cost_low)}, (identities[0], inputs))


def estimate(pairs):
    groups = {order: [pair["log_ratio"] for pair in pairs if tuple(pair["order"]) == order]
              for order in (TARGETS, TARGETS[::-1])}
    forward, reverse = groups.values()
    result = {
        "pairs_by_order": {"forward": len(forward), "reverse": len(reverse)},
        "relative_change_pct_by_order": {
            name: [100 * math.expm1(value) for value in values]
            for name, values in (("forward", forward), ("reverse", reverse))
        },
        "order_adjusted_target_change_pct": None,
        "second_position_change_pct": None,
        "classification": "ORDEM_AUSENTE",
    }
    if forward and reverse:
        fwd, rev = statistics.fmean(forward), statistics.fmean(reverse)
        result["order_adjusted_target_change_pct"] = 100 * math.expm1((fwd + rev) / 2)
        result["second_position_change_pct"] = 100 * math.expm1((fwd - rev) / 2)
        result["within_order_log_ratio_sd"] = {
            name: statistics.stdev(values) if len(values) > 1 else None
            for name, values in (("forward", forward), ("reverse", reverse))
        }
        result["classification"] = ("DESCRITIVO_COM_REPETIÇÃO" if min(len(forward), len(reverse)) >= 2
                                    else "DESCRITIVO_SEM_REPETIÇÃO_NAS_DUAS_ORDENS")
    return result


def audit_series(paths):
    pairs, identities = zip(*(read_pair(path.resolve()) for path in paths), strict=True)
    pairs = sorted(pairs, key=lambda pair: pair["start"])
    if any(identity != identities[0] for identity in identities[1:]):
        raise ValueError("Proveniência divergente entre os pares.")
    if any(first["end"] > second["start"] for first, second in zip(pairs, pairs[1:])):
        raise ValueError("Pares repetidos ou sobrepostos.")
    for key in ("result_sha256", "sampler_sha256"):
        ids = [arm[key] for pair in pairs for arm in pair["arms"]]
        if len(ids) != len(set(ids)):
            raise ValueError("A série repete braços já considerados.")
    return {"estimate": estimate(pairs), "pairs": pairs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", nargs="+", type=Path, help="diretórios dos pares selados")
    args = parser.parse_args()
    try:
        report = audit_series(args.pairs)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False, default=datetime.isoformat))


if __name__ == "__main__":
    main()
