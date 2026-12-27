#!/usr/bin/env python3
"""Compara duas rodadas RC.2 Docker de instância única sob 4 e 8 vCPUs SBC."""

import argparse
from datetime import datetime
import json
import math
from pathlib import Path
import re

from run import RC2_SHA256, digest
from system_sampler import summarize


MODES = {"standard": "reference", "luminor": "optimized"}
RUNNER = "research/performance-lab-v3/candidate/docker-isolated.sh"
SOURCES = {
    RUNNER,
    "benchmarks/capacity-cps10/generator/experiment.py",
    "benchmarks/capacity-cps10/generator/scenarios.py",
    "benchmarks/capacity-cps10/generator/system_sampler.py",
    "research/performance-lab-v3/candidate/docker-run.py",
}


def read_json(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def cpuset(value):
    cpus = set()
    for part in value.split(","):
        first, marker, last = part.partition("-")
        try:
            low, high = int(first), int(last if marker else first)
        except ValueError:
            raise ValueError(f"cpuset inválido: {value}") from None
        require(0 <= low <= high < 65536, f"cpuset inválido: {value}")
        cpus.update(range(low, high + 1))
    return cpus


def read_environment(path):
    labels = ("Cpus_allowed_list:", "cpuset.cpus.effective", "cpu.max", "memory.max")
    values = {}
    for line in path.read_text().splitlines():
        fields = line.split(maxsplit=1)
        if fields and fields[0] in labels:
            require(len(fields) == 2 and fields[0] not in values, "limites de contêiner ambíguos")
            values[fields[0]] = fields[1].strip()
    require(values.keys() == set(labels), "faltam limites de CPU ou memória do contêiner")
    return values


def sha256(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def artifact_sha(bridge, name, manifest):
    require(isinstance(name, str) and Path(name).name == name, "arquivo inválido no inventário da rodada")
    fingerprint = digest(bridge / name)
    require(manifest.get(name) == fingerprint, f"manifesto divergente em {name}")
    return fingerprint


def verify_audio(audio, result, fingerprint, bridge, manifest):
    require(audio["status"] == "PASS_SAMPLED_STEADY_TONES" and audio["result_sha256"] == fingerprint,
            "aprovação amostral de áudio ausente ou vinculada a outro resultado")
    samples = result["rtp_samples"]
    captures = audio["captures"]
    require(samples and len(samples) == len(captures) == result["parameters"]["rtp_sample_count"],
            "quantidade de capturas auditadas diverge do plano")
    expected = {}
    for shard in result["parameters"]["shards"]:
        for destination, source in (("uac", "uas"), ("uas", "uac")):
            expected[shard[f"{destination}_ip"]] = (
                result["fixtures"][destination]["codec"], result["fixtures"][source]["frequency_hz"])
    windows = 0
    for sample, capture in zip(samples, captures, strict=True):
        evidence = sample["capture_file"]
        require(not sample["packet_cap_hit"] and sample["capture_log_dropped"] == "0 packets dropped by kernel"
                and capture["capture_sha256"] == evidence["sha256"] == artifact_sha(bridge, evidence["path"], manifest),
                "PCAP amostral divergente ou com descartes")
        rows = capture["directions"]
        observed = {row["destination"]: (row["codec"], row["frequency_hz"]) for row in rows}
        require(len(rows) == len(expected) and observed == expected, "direções ou tons divergentes no relatório de áudio")
        for row in rows:
            require(not row["wrong_codec_datagrams"] and row["tested"], "amostra sem prova do codec negociado")
            for track in row["tested"]:
                require(track["pass"] is True and track["windows"] >= 2
                        and math.ceil(track["windows"] * 0.9) <= track["matched"] <= track["windows"],
                        "trilha de áudio amostral inelegível")
                windows += track["windows"]
    return windows


def verify_topology(result, budget, poller_size, sbc):
    topology = result["rtpengine_topology"]
    require(topology["verified"] is True and not topology["expect_io_uring"]
            and topology["expected_media_epolls"] == len(topology["media_epolls"]) == 1
            and topology["expected_poller_threads"] == budget
            and topology["executable_sha256"] == result["hashes_inputs"]["rtpengine"],
            "topologia ou ELF do RTPengine divergente")
    startup, sustained = topology["startup"], topology["sustained"]
    window = result["window"]
    require(startup["epoch"] < window["start_epoch"] <= sustained["epoch"] <= window["end_epoch"],
            "topologia sustentada fora da janela medida")
    require(startup["argv"] == sustained["argv"], "argv RTPengine mudou durante a rodada")
    for observation in (startup, sustained):
        pollers = observation["pollers"]
        require(len(pollers) == len({entry["tid"] for entry in pollers}) == budget
                and all(set(entry["cpus"]) == sbc for entry in pollers), "afinidade ou contagem de pollers divergente")
    argv = sustained["argv"]
    threads = [entry for entry in argv if entry.startswith("--num-threads=")]
    sizes = [entry for entry in argv if entry.startswith("--poller-size=")]
    require(threads == [f"--num-threads={budget}"] and sizes == [f"--poller-size={poller_size}"],
            "argumentos de workers ou poller-size divergentes")
    runtime = result["parameters"]["rc2_lib"]
    loaded = sorted(set(topology["loaded_libraries"]))
    require([entry for entry in loaded if "libbcg729.so" in Path(entry).name] == [runtime],
            "ELF G.729 mapeado diverge do perfil")
    return [entry for entry in argv if entry not in threads], loaded, topology["version"]


def inspect(directory, audio_path=None):
    bridge = directory / "bridge"
    manifest = {}
    for line in (bridge / "manifest.sha256").read_text().splitlines():
        checksum, name = line.split("  ", 1)
        require(sha256(checksum) and name not in manifest, "manifesto ambíguo")
        manifest[name] = checksum
    fingerprint = artifact_sha(bridge, "result.json", manifest)
    result = read_json(bridge / "result.json")
    launch = read_json(directory / "launch-profile.json")
    topology = read_json(directory / "cpu-topology.json")
    limits = read_environment(directory / "environment.txt")
    parameters, environment = result["parameters"], result["environment"]
    mode, budget = result["mode"], launch["sbc_cpu_count"]
    require(mode in MODES and result["classification"] == "PASS" and environment["dockerenv"] is True
            and parameters["capture"] == "sip" and parameters["rtp_capture"] == "sample"
            and launch["schema"] == 1 and launch["mode"] == mode and launch["instances"] == 1 and budget in (4, 8)
            and not any(launch[key] for key in ("wire", "wire_gzip", "pre_bye_quiet"))
            and launch["calls"] == parameters["target_calls"] and launch["window_s"] == parameters["window_s"],
            "rodada RC.2 Docker de instância única inelegível")
    hashes = result["hashes_inputs"]
    require(hashes["g729_encoder_lib"] == RC2_SHA256["reference"] and hashes["rc2_lib"] == RC2_SHA256[MODES[mode]],
            "biblioteca G.729 da fixture ou do daemon diverge da variante")
    sources, image = launch["source_sha256"], launch["image"]
    require(isinstance(image, str) and image.startswith("sha256:") and sha256(image[7:])
            and SOURCES <= sources.keys() and all(sha256(value) for value in sources.values())
            and digest(directory / "runner.sh") == sources[RUNNER], "imagem ou proveniência de fontes inválida")
    require(artifact_sha(bridge, "opensips.cfg", manifest) == result["config_sha256"], "configuração OpenSIPS divergente")
    for profile in result["fixtures"].values():
        require(artifact_sha(bridge, profile["file"], manifest) == profile["sha256"], "fixture de mídia divergente")
    for scenario in result["scenarios"].values():
        require(artifact_sha(bridge, scenario["path"], manifest) == scenario["sha256"], "cenário SIPp divergente")

    sbc = set(parameters["sbc_cpus"])
    gen = set(parameters["gen_cpus"])
    capture = parameters["tcpdump_cpu"]
    allowed = cpuset(launch["cpuset"])
    inventory = {int(number): row for number, row in topology["cpus"].items()}
    roles = {number: row["role"] for number, row in inventory.items()}
    expected_roles = ({number: "sbc" for number in sbc} | {number: "gen" for number in gen}
                      | {capture: "sip_rtp_capture"})
    require(len(sbc) == len(parameters["sbc_cpus"]) == budget and not sbc & gen and capture not in sbc | gen
            and roles == expected_roles and roles.keys() <= allowed
            and allowed == set(topology["cpus_allowed"]) == cpuset(limits["Cpus_allowed_list:"])
            == cpuset(limits["cpuset.cpus.effective"]), "inventário de afinidade efetiva divergente")
    siblings = {number: cpuset(row["smt"]) for number, row in inventory.items()}
    require(all(number in peers for number, peers in siblings.items())
            and len(set().union(*siblings.values())) == sum(map(len, siblings.values())),
            "papéis compartilham grupo SMT")
    argv, libraries, version = verify_topology(result, budget, launch["poller_size"], sbc)
    if audio_path is None:
        audio_path = directory / "decoded-audio-audit.json"
        if not audio_path.is_file():
            audio_path = directory / "audio-audit.json"
    audio = read_json(audio_path)
    windows = verify_audio(audio, result, fingerprint, bridge, manifest)

    system, window, row = result["system"], result["window"], result["metrics_row"]
    cpu = system["cpu"]
    require(set(cpu["cpus_sbc"]) == sbc and set(cpu["cpus_generator"]) == gen
            and len(cpu["process_pids"]["rtpengine"]) == 1, "telemetria de instância única ou afinidade divergente")
    artifact_sha(bridge, "sampler.jsonl", manifest)
    replay = summarize(bridge / "sampler.jsonl", cpu["cpus_sbc"], cpu["cpus_generator"],
                       window_epoch=(window["start_epoch"], window["end_epoch"]))
    require(replay["valid"] and all(replay[key] == system[key] for key in
            ("cpu", "ng_total_delta", "window_samples", "cgroups")), "replay de CPU/NG/cgroup divergente")
    counters, cgroup = replay["ng_total_delta"], replay["cgroups"]["/"]
    packets, measured_s = counters["relayedpackets"], cpu["allocated_wall_s"]
    require(packets > 0 and not counters["relayedpacketerrors"] and not row["ng_calls_after_bye"]
            and row["active_avg"] > 0 and window["duration_s"] == parameters["window_s"]
            and 0.95 * window["duration_s"] <= measured_s <= window["duration_s"], "contadores NG ou janela inválidos")
    first, last = cgroup["first"], cgroup["last"]
    require(first["cpu_max"] == last["cpu_max"] == limits["cpu.max"]
            and cpuset(first["cpuset_cpus_effective"]) == cpuset(last["cpuset_cpus_effective"]) == allowed,
            "telemetria de orçamento do cgroup divergente")
    usage = last["cpu_stat"]["usage_usec"] - first["cpu_stat"]["usage_usec"]
    data = {
        "run": str(directory), "mode": mode, "sbc_cpu_count": budget, "sbc_cpus": sorted(sbc),
        "cpuset": sorted(allowed), "cpu_inventory": inventory, "poller_size": launch["poller_size"],
        "revision": launch["revision"], "result_sha256": fingerprint, "audio_audit_sha256": digest(audio_path),
        "audio_windows": windows, "start": result["started_utc"], "end": result["ended_utc"],
        "slice_duration_s": window["duration_s"], "measured_cpu_window_s": measured_s, "target_calls": parameters["target_calls"],
        "attempts": row["uac_sbc_attempts"], "calls": row["successful_calls"], "active_calls_avg": row["active_avg"],
        "caps": row["caps_observed"], "cps": row["cps_observed"], "ng_packets": packets,
        "ng_packets_per_second": packets / measured_s, "cpu_us_per_packet": 1e6 * cpu["rtpengine_process_cpu_s"] / packets,
        "sipp_cpu_us_per_packet": 1e6 * cpu["sipp_process_cpu_s"] / packets, "container_cpu_us_per_packet": usage / packets,
        "cpu_us_per_active_call_second": 1e6 * cpu["rtpengine_process_cpu_s"] / measured_s / row["active_avg"],
        "rtpengine_core_pct": cpu["rtpengine_process_core_avg_pct"], "host_selected_busy_pct": cpu["host_selected_avg_busy_pct"],
        "rss_mib": row["sbc_rss_peak_mb"], "sip_p99_ms": row["setup_p99_ms"],
        "rtp_p95_ms": row["rtp_forward_delay_p95_ms"], "rtp_p99_ms": row["rtp_forward_delay_p99_ms"],
        "ingress_jitter_max_ms": row["rtp_uac_to_sbc_jitter_max_ms"],
    }
    identity = {
        "mode": mode, "parameters": {key: value for key, value in parameters.items() if key != "sbc_cpus"},
        "image": image, "sources": sources, "runtime_hashes": hashes, "rtpengine_version": version,
        "libraries": libraries, "argv": argv, "config": result["config_sha256"],
        "scenarios": result["scenarios"], "fixtures": result["fixtures"], "schedule": result["schedule"],
        "cpu_max": limits["cpu.max"], "memory_max": limits["memory.max"], "kernel": environment["kernel"],
        "cpu_model": environment["cpu_model"], "audio_preroll_ms": audio["g729_decoder_preroll_ms"],
    }
    return data, identity


def compare(arms):
    (first, first_identity), (second, second_identity) = arms
    require({first["sbc_cpu_count"], second["sbc_cpu_count"]} == {4, 8}, "o par exige um braço 1×4 e um 1×8")
    epochs = [datetime.fromisoformat(row[key]) for row in (first, second) for key in ("start", "end")]
    require(all(epoch.utcoffset() is not None for epoch in epochs) and epochs[0] < epochs[1] <= epochs[2] < epochs[3],
            "rodadas sobrepostas ou fora de ordem cronológica")
    differences = sorted(key for key in first_identity.keys() | second_identity.keys()
                         if first_identity.get(key) != second_identity.get(key))
    require(not differences, "perfis diferentes entre as rodadas: " + ", ".join(differences))
    control, candidate = sorted((first, second), key=lambda row: row["sbc_cpu_count"])
    original, expanded = set(control["sbc_cpus"]), set(candidate["sbc_cpus"])
    additional = expanded - original
    control_inventory, candidate_inventory = control["cpu_inventory"], candidate["cpu_inventory"]
    base_cpuset, new_cpuset = set(control["cpuset"]), set(candidate["cpuset"])
    require(original < expanded and len(additional) == 4 and base_cpuset < new_cpuset
            and new_cpuset - base_cpuset == additional
            and candidate_inventory.keys() - control_inventory.keys() == additional
            and all(candidate_inventory.get(cpu) == role for cpu, role in control_inventory.items())
            and all(candidate_inventory[cpu]["role"] == "sbc" for cpu in additional),
            "1×8 deve acrescentar apenas quatro vCPUs SBC e preservar os demais papéis")
    for key in ("attempts", "calls", "active_calls_avg", "caps", "cps", "ng_packets_per_second"):
        a, b = control[key], candidate[key]
        require(math.isfinite(a) and math.isfinite(b) and min(a, b) > 0 and abs(b - a) <= a * 0.01,
                f"diferença superior a 1% ou medida inválida na carga entregue: {key}")
    metrics = ("cpu_us_per_packet", "sipp_cpu_us_per_packet", "container_cpu_us_per_packet")
    require(all(row[key] > 0 and math.isfinite(row[key]) for row in (control, candidate) for key in metrics),
            "contadores de CPU inválidos")
    return {
        "scope": "exploratory_docker_rc2_single_instance_sampled_synthetic_tones",
        "arms": [first, second], "added_sbc_cpus": sorted(additional),
        "comparison_1x8_vs_1x4_percent": {key: 100 * (candidate[key] / control[key] - 1) for key in metrics},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path, help="primeira rodada cronológica")
    parser.add_argument("second", type=Path, help="segunda rodada cronológica")
    parser.add_argument("--audio-first", type=Path, help="relatório de áudio da primeira rodada")
    parser.add_argument("--audio-second", type=Path, help="relatório de áudio da segunda rodada")
    args = parser.parse_args()
    try:
        report = compare((inspect(args.first, args.audio_first), inspect(args.second, args.audio_second)))
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"FAIL {error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
