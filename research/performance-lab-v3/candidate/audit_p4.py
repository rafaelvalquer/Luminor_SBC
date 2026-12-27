#!/usr/bin/env python3
"""Compara uma e duas instâncias Bridge no bloco P4 balanceado."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys

from run import GENERATOR, digest
from system_sampler import SBC_SERVICE_NAMES, summarize


def replay_window(path, result, expected_instances, *, verify_cgroups=False):
    p4 = result["p4"]
    original = result["system"]
    cpu = original["cpu"]
    instances = original["rtpengine_instances"]
    if (result["classification"] != "PASS" or not p4["topology_verified"] or not p4["counters_verified"]
            or not instances["complete"] or len(instances["ports"]) != expected_instances):
        raise ValueError(f"{path}: verificação SIP/RTP ou topologia P4 reprovada")
    identities = {int(port): (state["pid"], state["start_ticks"]) for port, state in instances["ports"].items()}
    window = result["window"]
    services = SBC_SERVICE_NAMES if "p4_full_services" in result else ()
    replay = summarize(
        path / "bridge/sampler.jsonl", cpu["cpus_sbc"], cpu["cpus_generator"],
        window_epoch=(window["start_epoch"], window["end_epoch"]), rtpengine_instances=identities,
        sbc_services=services,
    )
    keys = ("cpu", "rtpengine_instances", "ng_total_delta", "window_samples")
    if verify_cgroups:
        keys += ("cgroups",)
    if not replay["valid"] or any(replay[key] != original[key] for key in keys):
        raise ValueError(f"{path}: replay CPU/NG divergente")
    if services:
        recorded = original["sbc_services"]
        replayed = replay["sbc_services"]
        if set(recorded) != set(services) or any(
                replayed[name].get(key) != value for name, metrics in recorded.items()
                for key, value in metrics.items()):
            raise ValueError(f"{path}: replay dos serviços SBC divergente")
    if not 0.95 * window["duration_s"] <= cpu["allocated_wall_s"] <= window["duration_s"]:
        raise ValueError(f"{path}: cobertura insuficiente da janela sustentada")
    delta = replay["ng_total_delta"]
    if delta["relayedpackets"] <= 0 or delta["relayedpacketerrors"] != 0:
        raise ValueError(f"{path}: contagem NG vazia ou com erros")
    return cpu, instances, delta


def inspect(path, expected_instances):
    subprocess.run(["sha256sum", "--strict", "--quiet", "--check", "manifest.sha256"], cwd=path / "bridge", check=True)
    execution = json.loads((path / "execution.json").read_bytes())
    occupancy = [json.loads(line) for line in (path / "occupancy.jsonl").read_bytes().splitlines()]
    if (execution["exit_code"] != 0 or execution["bench_shared"] or len(occupancy) < 2
            or len(occupancy) != execution["occupancy_samples"] or any(row["outside"] for row in occupancy)):
        raise ValueError(f"{path}: rodada compartilhada, incompleta ou sem ocupação válida")
    result = json.loads((path / "bridge/result.json").read_bytes())
    begin, end = (datetime.fromisoformat(result[key]) for key in ("started_utc", "ended_utc"))
    times = [row["epoch"] for row in occupancy]
    if (times[0] > begin.timestamp() or times[-1] < end.timestamp() - 2
            or any(not 0 < right - left <= 2 for left, right in zip(times, times[1:]))):
        raise ValueError(f"{path}: monitor não cobre a execução")
    cpu, instances, delta = replay_window(path, result, expected_instances)
    p4 = result["p4"]
    parameters = result["parameters"]
    profile = {key: parameters[key] for key in (
        "target_calls", "caps", "window_s", "settle_s", "shard_count",
        "sbc_cpus", "gen_cpus", "uac_cpus", "uas_cpus", "tcpdump_cpu", "rtp_sample_count",
        "sipp_no_stdin", "mode_spec",
    )}
    environment = {key: result["environment"][key] for key in ("hostname", "kernel", "cpu_model")}
    runtime = p4.get("loaded_runtime")
    mapped_libraries = None
    if runtime is not None:
        if runtime.keys() != instances["ports"].keys():
            raise ValueError(f"{path}: inventário de runtime incompleto por porta NG")
        maps = {tuple(daemon["loaded_libraries"]) for daemon in runtime.values()}
        if (len(maps) != 1 or () in maps
                or any(daemon["executable_sha256"] != result["hashes_inputs"]["rtpengine"]
                       for daemon in runtime.values())):
            raise ValueError(f"{path}: executáveis ou bibliotecas divergentes entre daemons")
        mapped_libraries = maps.pop()
    identity = (result["hashes_inputs"], profile, environment, p4["selection"], mapped_libraries)
    row = result["metrics_row"]
    return {
        "directory": str(path), "instances": expected_instances, "start": begin, "end": end,
        "manifest_sha256": digest(path / "bridge/manifest.sha256"), "occupancy_samples": len(occupancy),
        "ng_packets": delta["relayedpackets"], "cpu_s": cpu["rtpengine_process_cpu_s"],
        "cpu_us_per_packet": 1e6 * cpu["rtpengine_process_cpu_s"] / delta["relayedpackets"],
        "calls": row["successful_calls"], "sip_p99_ms": row["setup_p99_ms"],
        "rtp_p99_ms": row["rtp_forward_delay_p99_ms"], "rss_mib": row["sbc_rss_peak_mb"],
    }, identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("arms", nargs=4, type=Path, metavar="RODADA", help="ordem 1×4, 2×2, 2×2, 1×4")
    args = parser.parse_args()
    try:
        rows, identities = zip(*(inspect(path.resolve(), expected)
                                 for path, expected in zip(args.arms, (1, 2, 2, 1), strict=True)), strict=True)
        if any(identity != identities[0] for identity in identities[1:]):
            raise ValueError("Proveniência diferente entre os braços P4")
        if any(old["end"] > new["start"] for old, new in zip(rows, rows[1:])):
            raise ValueError("Rodadas P4 sobrepostas ou fora da ordem prevista")
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")
    costs = [row["cpu_us_per_packet"] for row in rows]
    print(json.dumps({"scope": "exploratory_p4_only", "sampler_source_sha256": digest(GENERATOR.parent / "system_sampler.py"),
                      "p4_dual_cpu_delta_percent": [100 * (costs[1] / costs[0] - 1),
                                                   100 * (costs[2] / costs[3] - 1)], "arms": rows},
                     indent=2, default=datetime.isoformat))


if __name__ == "__main__":
    main()
