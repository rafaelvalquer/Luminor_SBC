#!/usr/bin/env python3
"""Compara topologias P4 em rodadas Docker com auditoria completa de mídia."""

import argparse
from datetime import datetime
import json
from pathlib import Path

from audit_p4 import replay_window
from run import digest
from experiment import parse_cpus
from scenarios import P4_CODEC_BY_MODE


GATES = {"manifest", "delete", "payload-1", "payload-2", "payload-3", "wire", "result"}


def read_json(path):
    return json.loads(path.read_bytes())


def inspect(audit, *, require_topology=False):
    run = audit.parent
    gates = (audit / "gates.tsv").read_text().splitlines()
    if len(gates) != len(GATES) or set(gates) != {f"{name}\t0" for name in GATES}:
        raise ValueError(f"{audit}: a auditoria completa de mídia precisa passar")

    bridge_path = run / "bridge/result.json"
    result = read_json(bridge_path)
    wire = read_json(audit / "wire.out")
    codec = P4_CODEC_BY_MODE.get(result.get("mode"))
    if (codec is None or wire.get("codec", "PCMA") != codec or not result["environment"]["dockerenv"]
            or wire["scope"] != "p4_bridge_wire_rtp_headers_only" or wire["status"] != "PASS"
            or wire["inputs_sha256"]["bridge"]["result.json"] != digest(bridge_path)):
        raise ValueError(f"{audit}: o replay deve comprovar o mesmo resultado P4 Docker")

    recorder_path = run / "wire/recorder.json"
    recorder = read_json(recorder_path)
    if wire["inputs_sha256"]["recorder"]["recorder.json"] != digest(recorder_path):
        raise ValueError(f"{audit}: metadados do recorder divergentes do replay")

    p4 = result["p4"]
    runtime = p4["loaded_runtime"]
    instances = len(runtime)
    cpus = result["system"]["cpu"]["cpus_sbc"]
    if len(cpus) not in (4, 8) or instances not in (1, 2, 4, 8) or instances > len(cpus):
        raise ValueError(f"{audit}: topologia fora da matriz de quatro ou oito CPUs")
    cpu, observed, delta = replay_window(run, result, instances, verify_cgroups=True)
    libraries = {tuple(row["loaded_libraries"]) for row in runtime.values()}
    if (runtime.keys() != observed["ports"].keys() or len(libraries) != 1 or () in libraries
            or any(row["executable_sha256"] != result["hashes_inputs"]["rtpengine"] for row in runtime.values())):
        raise ValueError(f"{audit}: executáveis e bibliotecas diferentes no inventário RTPengine")

    parameters = result["parameters"]
    profile = {key: parameters[key] for key in (
        "target_calls", "caps", "window_s", "settle_s", "shard_count", "sbc_cpus", "gen_cpus", "uac_cpus",
        "uas_cpus", "tcpdump_cpu", "rtp_sample_count", "rtp_sample_seconds", "sipp_no_stdin", "mode_spec",
    )}
    profile["rtp_sample_guard_s"] = parameters.get("rtp_sample_guard_s", 0.0)
    environment = result["environment"]
    schedule = result["schedule"]
    limits = {}
    for line in (run / "environment.txt").read_text().splitlines():
        key, _, value = line.partition(" ")
        if key in ("cpu.max", "memory.max", "cpuset.cpus.effective"):
            limits[key] = value.strip()
    if len(limits) != 3 or not all(limits.values()):
        raise ValueError(f"{audit}: faltam limites observados de CPU, cpuset ou memória")
    topology_path = run / "cpu-topology.json"
    topology = None
    topology_sha256 = recorder.get("cpu_topology_sha256")
    if require_topology or topology_sha256 is not None or topology_path.is_file():
        if topology_sha256 is None or digest(topology_path) != topology_sha256:
            raise ValueError(f"{audit}: inventário de CPU ausente ou divergente do recorder")
        topology = read_json(topology_path)
        groups = {
            "sbc": cpus, "gen": cpu["cpus_generator"],
            "sip_capture": [parameters["tcpdump_cpu"]], "rtp_capture": [recorder["cpu"]],
        }
        if recorder["compression_cpu"] is not None:
            groups["compression"] = [recorder["compression_cpu"]]
        expected = {str(number): role for role, numbers in groups.items() for number in numbers}
        roles = {number: entry["role"] for number, entry in topology["cpus"].items()}
        if (expected != roles or topology["cpuset"] != limits["cpuset.cpus.effective"]
                or len({entry["smt"] for entry in topology["cpus"].values()}) != len(roles)):
            raise ValueError(f"{audit}: inventário de CPU incompatível com as afinidades registradas")
    identity = {
        "mode": result["mode"],
        "runtime": result["hashes_inputs"], "libraries": list(libraries.pop()), "profile": profile,
        "kernel": environment["kernel"], "cpu_model": environment["cpu_model"],
        "cpuset": cpu["cpus_allowed"], "cgroup": limits, "selection": result["p4"]["selection"],
        "cpu_topology": topology,
        "runner_sha256": digest(run / "runner.sh"),
        "recorder": {key: recorder.get(key) for key in ("format", "cpu", "compression_cpu", "snaplen", "filter", "argv")},
        "quiet_ms": schedule.get("rtp_quiet_ms", 0), "fixtures": result["fixtures"],
    }
    generator_contract = {
        "shards": parameters["shards"], "scenarios": result["scenarios"], "schedule": schedule,
        "pools": [{key: daemon[key] for key in ("set_id", "ng_port", "port_min", "port_max")}
                  for daemon in p4["daemons"]],
        "trunk_sets": p4["ingress_trunk_sets"], "targets": p4["calls_target_by_ng_port"],
    }
    row = result["metrics_row"]
    if row["ng_calls_after_bye"] or row["active_avg"] <= 0 or row["caps_observed"] <= 0:
        raise ValueError(f"{audit}: concorrência, CAPS ou drenagem inválidos")
    sip_latency = result["sip_pcap"]["pairs"]["uac_sbc"]["setup_latency_ms"]
    launch_path = run / "launch-profile.json"
    launch = read_json(launch_path) if launch_path.is_file() else {}
    packets = delta["relayedpackets"]
    container = result["system"]["cgroups"]["/"]
    first_stat = container["first"]["cpu_stat"]
    last_stat = container["last"]["cpu_stat"]
    usage = last_stat["usage_usec"] - first_stat["usage_usec"]
    if (container["samples"] != result["system"]["window_samples"] or usage <= 0
            or last_stat["nr_throttled"] != first_stat["nr_throttled"]
            or container["memory_events_delta"]["oom_kill"] != 0):
        raise ValueError(f"{audit}: escopo do contêiner incompleto, com throttling ou OOM")
    return {
        "audit": str(audit), "instances": instances, "sbc_cpu_count": len(cpus), "mode": result["mode"],
        "start": result["started_utc"], "end": result["ended_utc"],
        "result_sha256": wire["inputs_sha256"]["bridge"]["result.json"], "wire_audit_sha256": digest(audit / "wire.out"),
        "cpu_topology_sha256": topology_sha256,
        "docker_image": launch.get("image"), "tested_source_sha256": launch.get("source_sha256"),
        "generator_contract": generator_contract,
        "calls": row["successful_calls"], "target_calls": parameters["target_calls"],
        "active_calls_avg": row["active_avg"], "caps": row["caps_observed"],
        "window_s": result["window"]["duration_s"], "attempts": row["uac_sbc_attempts"],
        "established": row["uac_sbc_established"], "completed": row["uac_sbc_completed"],
        "ng_packets": packets, "ng_packets_per_second": packets / cpu["allocated_wall_s"],
        "cpu_us_per_packet": 1e6 * cpu["rtpengine_process_cpu_s"] / packets,
        "rtpengine_cpu_us_per_active_call_second": (
            1e6 * cpu["rtpengine_process_cpu_s"] / cpu["allocated_wall_s"] / row["active_avg"]
        ),
        "sipp_cpu_us_per_ng_packet": 1e6 * cpu["sipp_process_cpu_s"] / packets,
        "container_cpu_us_per_ng_packet": usage / packets,
        "container_cpu_s": usage / 1e6,
        "container_cpu_cores_avg": usage / 1e6 / cpu["allocated_wall_s"],
        "container_mem_peak_sampled_mib": container["memory_current_peak_bytes"] / 2**20,
        "rtpengine_core_pct": cpu["rtpengine_process_core_avg_pct"],
        "host_selected_busy_pct": cpu["host_selected_avg_busy_pct"], "rss_mib": row["sbc_rss_peak_mb"],
        "sip_p95_ms": sip_latency["p95"], "sip_p99_ms": row["setup_p99_ms"],
        "rtp_p50_ms": row["rtp_forward_delay_p50_ms"], "rtp_p95_ms": row["rtp_forward_delay_p95_ms"],
        "rtp_p99_ms": row["rtp_forward_delay_p99_ms"],
        "ingress_jitter_max_ms": row["rtp_uac_to_sbc_jitter_max_ms"],
        "egress_jitter_max_ms": row["rtp_sbc_to_uas_jitter_max_ms"],
    }, identity


def validate_arms(arms):
    first, first_identity = arms[0]
    for row, identity in arms[1:]:
        differences = sorted(key for key in first_identity.keys() | identity.keys()
                             if first_identity.get(key) != identity.get(key))
        if differences:
            raise ValueError(f"perfis diferentes entre as rodadas: {', '.join(differences)}")
        for field in ("docker_image", "tested_source_sha256"):
            if first.get(field) is not None and row.get(field) is not None and first[field] != row[field]:
                raise ValueError(f"proveniência diferente entre as rodadas: {field}")
    rows = [row for row, _ in arms]
    for previous, current in zip(rows, rows[1:]):
        if datetime.fromisoformat(previous["end"]) > datetime.fromisoformat(current["start"]):
            raise ValueError("rodadas sobrepostas ou fora de ordem cronológica")
    for field in ("active_calls_avg", "caps", "ng_packets_per_second"):
        loads = [row[field] for row in rows]
        if max(loads) / min(loads) > 1.01:
            raise ValueError(f"diferença superior a 1% na carga entregue: {field}")
    return sorted(rows, key=lambda row: row["instances"])


def compare(arms):
    if {row["instances"] for row, _ in arms} != {1, 2}:
        raise ValueError("o par exige um braço com uma instância e um braço com duas")
    control, dual = validate_arms(arms)
    return 100 * (dual["cpu_us_per_packet"] / control["cpu_us_per_packet"] - 1)


def compare_matrix(arms):
    control, *candidates = validate_arms(arms)
    if (control["instances"] != 1
            or len({row["instances"] for row in (control, *candidates)}) != len(arms)):
        raise ValueError("a matriz exige uma instância de controle e topologias distintas")
    return [{
        "instances": row["instances"],
        "cpu_delta_percent": 100 * (row["cpu_us_per_packet"] / control["cpu_us_per_packet"] - 1),
        "container_cpu_delta_percent": 100 * (row["container_cpu_us_per_ng_packet"]
                                               / control["container_cpu_us_per_ng_packet"] - 1),
        "rss_delta_mib": row["rss_mib"] - control["rss_mib"],
        "sip_p99_delta_ms": row["sip_p99_ms"] - control["sip_p99_ms"],
        "rtp_p99_delta_ms": row["rtp_p99_ms"] - control["rtp_p99_ms"],
    } for row in candidates]


def compare_cpu_budget(arms):
    (four, base), (eight, expanded) = sorted(arms, key=lambda arm: arm[0]["sbc_cpu_count"])
    if (four["sbc_cpu_count"], eight["sbc_cpu_count"]) != (4, 8) or four["instances"] != eight["instances"]:
        raise ValueError("a comparação de escala exige quatro e oito CPUs com a mesma quantidade de instâncias")
    if (len(four["generator_contract"]["shards"]) != 8
            or four["generator_contract"] != eight["generator_contract"]):
        raise ValueError("a comparação de escala exige o mesmo gerador de oito shards, calendário e pools")
    if not all(four.get(key) is not None and four[key] == eight.get(key)
               for key in ("docker_image", "tested_source_sha256")):
        raise ValueError("a comparação de escala exige imagem e fontes registradas e iguais")
    base_cpus = base["cpu_topology"]["cpus"]
    expanded_cpus = expanded["cpu_topology"]["cpus"]
    added = expanded_cpus.keys() - base_cpus.keys()
    if (len(added) != 4 or any(expanded_cpus[number]["role"] != "sbc" for number in added)
            or any(expanded_cpus.get(number) != info for number, info in base_cpus.items())):
        raise ValueError("a comparação de escala exige o mesmo mapa de CPUs e quatro vCPUs adicionais apenas no SBC")
    for row, identity in arms:
        topology = identity["cpu_topology"]
        if set(parse_cpus(topology["cpuset"])) != {int(number) for number in topology["cpus"]}:
            raise ValueError("cpuset de escala contém CPUs sem função registrada")
        observed_sbc = sum(info["role"] == "sbc" for info in topology["cpus"].values())
        if observed_sbc != row["sbc_cpu_count"]:
            raise ValueError("orçamento SBC divergente do inventário de CPUs")
    normalized = []
    for row, original in arms:
        identity = {key: value for key, value in original.items() if key not in ("cpuset", "cpu_topology")}
        identity["profile"] = {key: value for key, value in original["profile"].items() if key != "sbc_cpus"}
        identity["cgroup"] = {key: value for key, value in original["cgroup"].items()
                              if key != "cpuset.cpus.effective"}
        normalized.append((row, identity))
    validate_arms(normalized)
    return {
        "instances": four["instances"],
        "cpu_delta_percent": 100 * (eight["cpu_us_per_packet"] / four["cpu_us_per_packet"] - 1),
        "sipp_cpu_delta_percent": 100 * (eight["sipp_cpu_us_per_ng_packet"] / four["sipp_cpu_us_per_ng_packet"] - 1),
        "container_cpu_delta_percent": 100 * (eight["container_cpu_us_per_ng_packet"]
                                               / four["container_cpu_us_per_ng_packet"] - 1),
        "rss_delta_mib": eight["rss_mib"] - four["rss_mib"],
        "sip_p99_delta_ms": eight["sip_p99_ms"] - four["sip_p99_ms"],
        "rtp_p99_delta_ms": eight["rtp_p99_ms"] - four["rtp_p99_ms"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audits", nargs="+", type=Path, help="diretórios audit.* em ordem cronológica")
    comparisons = parser.add_mutually_exclusive_group()
    comparisons.add_argument("--matrix", action="store_true", help="compara entre duas e quatro topologias")
    comparisons.add_argument("--cpu-budget", action="store_true", help="compara quatro e oito CPUs com gerador fixo")
    args = parser.parse_args()
    if args.matrix and not 2 <= len(args.audits) <= 4:
        parser.error("a matriz exige entre duas e quatro topologias")
    if args.cpu_budget and len(args.audits) != 2:
        parser.error("a comparação de escala exige dois braços")
    if not args.matrix and len(args.audits) not in (1, 2):
        parser.error("use um braço para revisar CPU/NG ou dois para comparar topologias")
    try:
        arms = [inspect(path.resolve(), require_topology=args.matrix or args.cpu_budget) for path in args.audits]
        report = {"scope": "docker_loopback_exploratory", "cpu_counter_scope": "process_ticks_container_cgroup_and_guest_vcpu_counters",
                  "arms": [row for row, _ in arms]}
        if args.matrix:
            report["comparisons_to_single"] = compare_matrix(arms)
        elif args.cpu_budget:
            report["cpu_budget_comparison"] = compare_cpu_budget(arms)
        elif len(arms) == 2:
            report["dual_cpu_delta_percent"] = compare(arms)
            control, dual = sorted(report["arms"], key=lambda row: row["instances"])
            report["dual_minus_control_selected_busy_pp"] = dual["host_selected_busy_pct"] - control["host_selected_busy_pct"]
            report["dual_minus_control_sipp_cpu_us_per_ng_packet"] = (
                dual["sipp_cpu_us_per_ng_packet"] - control["sipp_cpu_us_per_ng_packet"]
            )
            report["dual_container_cpu_per_packet_delta_percent"] = 100 * (
                dual["container_cpu_us_per_ng_packet"] / control["container_cpu_us_per_ng_packet"] - 1
            )
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
