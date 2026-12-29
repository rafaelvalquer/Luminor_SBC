#!/usr/bin/env python3
"""Compara topologias P4 com auditoria completa de mídia."""

import argparse
from bisect import bisect_left, bisect_right
from datetime import datetime
import json
from pathlib import Path
import re
import sys

from audit_p4 import replay_window
from run import REPO, digest
from scenarios import P4_CODEC_BY_MODE


GATES = {"manifest", "delete", "payload-1", "payload-2", "payload-3", "wire", "result"}
MAX_HOST_SAMPLE_GAP_S = 15
NATIVE_MACHINE = "ryzen-wsl2-native"


def read_json(path):
    return json.loads(path.read_bytes())


def inspect_rc1_revision(bridge, result):
    cfg = bridge / "opensips.cfg"
    artifact = cfg.read_bytes() if cfg.is_file() else b""
    manifest = bridge / "rc1-revision.json"
    expected = result["p4"].get("rc1_revision_sha256")
    effective = result["p4"].get("rc1_effective_config_sha256")
    marked = artifact.startswith(b"# luminor-requires: rc1-g729-lab-v1\n")
    calls = result.get("parameters", {}).get("target_calls", 0)
    requires_expanded_seal = result["p4"].get("rc1_ports") and calls > 1500
    if not (requires_expanded_seal or expected is not None or effective is not None or manifest.exists() or marked):
        return {}  # Older RC.1 runs precede the seal.
    if not result["p4"].get("rc1_ports") or not (expected and effective and manifest.is_file() and marked):
        raise ValueError("selo ou configuração efetiva RC.1 ausente ou incompatível com o perfil")
    if calls == 2000:
        samples = result.get("rtp_samples", [])
        if (result.get("machine") != NATIVE_MACHINE or result["parameters"].get("caps") != 10
                or result.get("window", {}).get("duration_s") != 300 or len(samples) != 3
                or any(sample.get("packet_cap") != 2_000_000 for sample in samples)):
            raise ValueError("parâmetros observados incompatíveis com o perfil RC.1 c2000")
    sys.path.insert(0, str(REPO / "research/performance-lab-v3/multi-instance"))
    from rc1_admission import CFGUTILS
    from rc1_revision import verify_effective_config, verify_revision

    sealed = (bridge / "opensips.rc1.cfg").read_bytes()
    revision = read_json(manifest)
    topology = revision["media"]
    cfgutils = None
    admission = result["p4"].get("rc1_admission")
    if requires_expanded_seal and ("admission" not in revision or admission is None):
        raise ValueError("prova de abertura da admissão RC.1 ausente no perfil expandido")
    if "admission" in revision or admission is not None:
        cfgutils = result["p4_full_services"]["component_sha256"][CFGUTILS]
        inputs = (bridge.parent / "native-inputs.txt").read_text(encoding="utf-8")
        mi_hashes = re.findall(r"(?m)^rc1_mi_datagram_sha256 ([0-9a-f]{64})$", inputs)
        private_mi = (
            rb'\nloadmodule "/scratch/mi_datagram\.so"\n'
            rb'modparam\("mi_datagram", "socket_name", "/tmp/p4-services-[a-z0-9_]+/sip/server\.sock"\)\n'
            rb'modparam\("mi_datagram", "unix_socket_mode", 0600\)\n'
        )
        if (not isinstance(admission, dict) or admission.get("closed_on_start") is not True
                or admission.get("closed_invite_status") != 503
                or admission.get("opened_after_ng_ready") is not True
                or admission.get("cfgutils_sha256") != cfgutils
                or admission.get("ng_ports") != sorted(d["ng_port"] for d in topology["daemons"])
                or mi_hashes != [admission.get("mi_datagram_sha256")]
                or len(re.findall(private_mi, artifact)) != 1):
            raise ValueError("prova de abertura da admissão RC.1 incompatível com o selo")
    verify_revision((bridge / "profile.json").read_bytes(), (bridge / "opensips.base.cfg").read_bytes(),
                    sealed, manifest.read_bytes(), expected, result["parameters"]["sbc_cpus"],
                    result["hashes_inputs"], cdr_nice=result["p4_full_services"].get("cdr_nice", 0),
                    capacity_calls=max(1500, result["parameters"]["target_calls"]),
                    admission_cfgutils_sha256=cfgutils)
    if digest(cfg) != effective or effective != result["config_sha256"]:
        raise ValueError("configuração efetiva RC.1 diverge da rodada auditada")
    verify_effective_config(sealed, artifact)
    if (result["p4"]["daemons"] != topology["daemons"]
            or result["p4"]["ingress_trunk_sets"] != topology["trunk_sets"]):
        raise ValueError("topologia observada diverge da revisão RC.1 selada")
    proof = {"rc1_revision_sha256": expected, "rc1_effective_config_sha256": effective}
    if admission is not None:
        proof["rc1_admission"] = admission
    return proof


def reject_observed_host_contention(path, window, *, require_coverage=False, native=False, external=False):
    if not path.exists():
        if require_coverage:
            raise ValueError(f"{path}: observação do host ausente")
        return

    start, stop = window["start_epoch"], window["end_epoch"]
    samples = []
    native_quiet = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if native:
            fields = line.split("\t")
            if external and (len(fields) != 4 or fields.pop() != "windows+other-wsl"):
                raise ValueError(f"{path}: observação externa deve incluir Windows e outras distribuições WSL")
            timestamp, status, pids = fields
            wsl_rc = {"quiet": "1", "busy": "0"}.get(status, "2")
            containers = NATIVE_MACHINE
        else:
            timestamp, containers, wsl_rc, pids = line.split("\t")
        observed = datetime.fromisoformat(timestamp)
        if observed.utcoffset() is None:
            raise ValueError(f"{path}: observação do host sem fuso horário")
        epoch = observed.timestamp()
        if require_coverage and samples and epoch <= samples[-1]:
            raise ValueError(f"{path}: observações do host fora de ordem")
        samples.append(epoch)
        if native:
            native_quiet.append(wsl_rc == "1" and not pids)
        if not start <= epoch < stop:
            continue
        if (wsl_rc == "0" and pids) or len(containers.split(",")) > 1:
            raise ValueError(f"{path}: concorrência de laboratório observada em {timestamp}")
        if wsl_rc != "1" or pids or not containers:
            raise ValueError(f"{path}: observação incompleta do host em {timestamp}")

    if require_coverage:
        first, last = bisect_right(samples, start) - 1, bisect_left(samples, stop)
        if (first < 0 or last == len(samples) or last - first < 2
                or any(right - left > MAX_HOST_SAMPLE_GAP_S
                       for left, right in zip(samples[first:last], samples[first + 1:last + 1]))):
            raise ValueError(f"{path}: observações insuficientes para cobrir a janela sustentada")
        if native and not all(native_quiet[first:last + 1]):
            raise ValueError(f"{path}: observação nativa incompleta ou concorrente nos limites da janela")


def clock_identity(run, result, result_hash):
    report = read_json(run / "clock-audit.json")
    if report.get("capacity_eligible") is False:
        raise ValueError(f"{run}: replay diagnóstico fora da comparação de capacidade")
    protocol = read_json(run / "clock-control/protocol-report.json")
    binding = report["original_capture_binding"]
    media = report["supplemental_media"]
    payload = media["payload_samples"]
    if (protocol["status"] != "PASS" or report["status"] != "PASS" or report["result_sha256"] != result_hash
            or binding["status"] != "PASS" or binding["capture_sha256"] != result["capture_file"]["sha256"]
            or media["status"] != "PASS" or len(payload) != 3 or not all(item["complete"] for item in payload)):
        raise ValueError(f"{run}: replay monotônico ou vínculo com a mídia incompleto")
    if result.get("p4", {}).get("rc1_admission") is not None:
        startup = report.get("rc1_startup_refusal", {})
        if startup.get("status") != "PASS" or startup.get("final_status") != 503 or startup.get("sip_datagrams") != 3:
            raise ValueError(f"{run}: replay não comprovou a recusa de arranque RC.1")
    names = ("monotonic.bin", "wall.pcap", "tcpdump.log")
    expected = {name: digest(run / "clock-control" / name) for name in names}
    if report["control_sha256"] != expected or protocol["inputs_sha256"] != expected:
        raise ValueError(f"{run}: hashes do sidecar divergentes")
    collector = protocol["collector"]
    identity = {key: collector[key] for key in ("cpu", "source_sha256", "executable_sha256")}
    pg_counters = (run / "postgres-resources-sample.txt").read_text(encoding="utf-8-sig").splitlines()
    position = pg_counters.index("cpuset.cpus.effective")
    pg_cpu = int(pg_counters[position + 1])
    if pg_cpu == identity["cpu"] or pg_cpu in result["system"]["cpu"]["cpus_allowed"]:
        raise ValueError(f"{run}: PostgreSQL sem CPU própria")
    identity["postgres_cpu"] = pg_cpu
    return identity


def inspect(audit, *, require_host_coverage=False, require_clock=False):
    run = audit.parent
    if (run / "ng-diagnostic.jsonl").exists():
        raise ValueError(f"{run}: rodada diagnóstica com sonda NG fora da comparação")
    if (run / "bridge/sip-process-order.jsonl").exists():
        raise ValueError(f"{run}: diagnóstico de ordem SIP/NG fora da comparação")
    if (run / "bridge/bridge-udp-events.bin").exists():
        raise ValueError(f"{run}: diagnóstico UDP por pacote fora da comparação")
    if (run / "sched-diagnostic.json").exists() or (run / "bridge/bridge-sched-meta.json").exists():
        raise ValueError(f"{run}: rodada diagnóstica com tracefs fora da comparação")
    launch = run / "launch-profile.json"
    if launch.exists():
        profile = read_json(launch)
        if profile.get("ng_diagnostic"):
            raise ValueError(f"{run}: lançamento com sonda NG fora da comparação")
        if profile.get("sip_process_order"):
            raise ValueError(f"{run}: lançamento diagnóstico de ordem SIP/NG fora da comparação")
        if profile.get("udp_stage_diagnostic"):
            raise ValueError(f"{run}: lançamento diagnóstico UDP fora da comparação")
        if profile.get("sched_diagnostic"):
            raise ValueError(f"{run}: lançamento com tracefs fora da comparação")
    for marker in ("docker-control-interrupted.json", "invalidated-host-observation.txt"):
        if (run / marker).exists():
            raise ValueError(f"{run}: execução invalidada pelo lançador ({marker})")
    bridge_path = run / "bridge/result.json"
    result = read_json(bridge_path) if bridge_path.is_file() else None
    if result is not None and "clock_control_profile" in result:
        raise ValueError(f"{run}: coletor diagnóstico fora da comparação de capacidade")
    collector = run / "clock-control/collector.json"
    if collector.is_file() and read_json(collector).get("tap_protocol") == "ETH_P_ALL":
        raise ValueError(f"{run}: coletor diagnóstico fora da comparação de capacidade")
    if result is not None and result.get("sip_process_order"):
        raise ValueError(f"{run}: resultado diagnóstico de ordem SIP/NG fora da comparação")
    if result is not None and "bridge_udp_stage" in result:
        raise ValueError(f"{run}: resultado diagnóstico UDP fora da comparação")
    if result is not None and result.get("bridge_engine_sched_diagnostic"):
        raise ValueError(f"{run}: resultado diagnóstico com tracefs fora da comparação")
    gates = (audit / "gates.tsv").read_text().splitlines()
    if len(gates) != len(GATES) or set(gates) != {f"{name}\t0" for name in GATES}:
        raise ValueError(f"{audit}: a auditoria completa de mídia precisa passar")

    if result is None:
        result = read_json(bridge_path)
    native = result.get("machine") == NATIVE_MACHINE
    if native:
        reject_observed_host_contention(run / "native-host-observations.tsv", result["window"],
                                        require_coverage=True, native=True)
        reject_observed_host_contention(run / "native-external-host-observations.tsv", result["window"],
                                        require_coverage=True, native=True, external=True)
    else:
        reject_observed_host_contention(run / "host-observations.tsv", result["window"],
                                        require_coverage=require_host_coverage)
    wire = read_json(audit / "wire.out")
    codec = P4_CODEC_BY_MODE.get(result.get("mode"))
    if (codec is None or wire.get("codec", "PCMA") != codec
            or bool(result["environment"]["dockerenv"]) == native
            or wire["scope"] != "p4_bridge_wire_rtp_headers_only" or wire["status"] != "PASS"
            or wire["inputs_sha256"]["bridge"]["result.json"] != digest(bridge_path)):
        raise ValueError(f"{audit}: o replay deve comprovar o mesmo resultado P4 e ambiente")

    rc1_evidence = inspect_rc1_revision(bridge_path.parent, result)

    recorder_path = run / "wire/recorder.json"
    recorder = read_json(recorder_path)
    if wire["inputs_sha256"]["recorder"]["recorder.json"] != digest(recorder_path):
        raise ValueError(f"{audit}: metadados do recorder divergentes do replay")

    runtime = result["p4"]["loaded_runtime"]
    instances = len(runtime)
    if instances not in (1, 2, 4):
        raise ValueError(f"{audit}: topologia fora do orçamento de quatro CPUs")
    cpu, observed, delta = replay_window(run, result, instances, verify_cgroups=True)
    if instances == 4 and len(cpu["cpus_sbc"]) != 4:
        raise ValueError(f"{audit}: o braço 4×1 exige quatro CPUs no SBC")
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
    packet_caps = {sample["packet_cap"] for sample in result.get("rtp_samples", [])}
    if len(packet_caps) != 1:
        raise ValueError(f"{audit}: limite de pacotes dos recortes ausente ou inconsistente")
    profile["rtp_sample_packets"] = packet_caps.pop()
    environment = result["environment"]
    schedule = result["schedule"]
    limits = {}
    for line in (run / "environment.txt").read_text().splitlines():
        key, _, value = line.partition(" ")
        if key in ("cpu.max", "memory.max", "cpuset.cpus.effective"):
            limits[key] = value.strip()
    if len(limits) != 3 or not all(limits.values()):
        raise ValueError(f"{audit}: faltam limites observados de CPU, cpuset ou memória")
    identity = {
        "environment_kind": "native-wsl2" if native else "docker",
        "machine": result.get("machine"),
        "mode": result["mode"],
        "runtime": result["hashes_inputs"], "libraries": list(libraries.pop()), "profile": profile,
        "kernel": environment["kernel"], "cpu_model": environment["cpu_model"],
        "cpuset": cpu["cpus_allowed"], "cgroup": limits, "selection": result["p4"]["selection"],
        "port_reserve_pct": result["p4"].get("port_reserve_pct", 25),
        "rc1_ports": result["p4"].get("rc1_ports", False),
        "runner_sha256": digest(run / "runner.sh"),
        "recorder": {key: recorder.get(key) for key in ("format", "cpu", "compression_cpu", "snaplen", "filter", "argv")},
        "quiet_ms": schedule.get("rtp_quiet_ms", 0), "fixtures": result["fixtures"],
    }
    if native:
        inputs = (run / "native-inputs.txt").read_text().splitlines()
        if len(inputs) < 2:
            raise ValueError(f"{audit}: manifesto nativo incompleto")
        revision = re.fullmatch(r"revision ([0-9a-f]{40})", inputs[0])
        packages = re.fullmatch(r"rootfs_packages_sha256 ([0-9a-f]{64})", inputs[1])
        if not revision or not packages:
            raise ValueError(f"{audit}: revisão ou manifesto de pacotes nativos ausente")
        if digest(run / "native-rootfs-packages.tsv") != packages[1]:
            raise ValueError(f"{audit}: manifesto de pacotes nativos divergente")
        identity["native_revision"] = revision[1]
        identity["native_rootfs_packages"] = packages[1]
    if full := result.get("p4_full_services"):
        if full.get("console", {}).get("status") != "PASS" or full.get("final_cdr", {}).get("status") != "PASS":
            raise ValueError(f"{audit}: CDR ou Console do perfil completo indisponível")
        identity["full_services"] = {
            "components": full["component_sha256"], "web": full["web_sha256"],
            "cdr_window_observed": "cdr_at_window_start" in full and "active_cdr" in full,
            "cdr_nice": full.get("cdr_nice", 0),
        }
    identity["has_clock_sidecar"] = (run / "clock-control").is_dir()
    if native or require_clock or (run / "clock-audit.json").is_file():
        identity["clock_control"] = clock_identity(run, result, digest(bridge_path))
    row = result["metrics_row"]
    if row["ng_calls_after_bye"] or row["active_avg"] <= 0 or row["caps_observed"] <= 0:
        raise ValueError(f"{audit}: concorrência, CAPS ou drenagem inválidos")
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
        **rc1_evidence,
        "audit": str(audit), "instances": instances, "mode": result["mode"],
        "start": result["started_utc"], "end": result["ended_utc"],
        "result_sha256": wire["inputs_sha256"]["bridge"]["result.json"], "wire_audit_sha256": digest(audit / "wire.out"),
        "docker_image": launch.get("image"), "postgres_image": launch.get("postgres_image"),
        "scratch_mib": launch.get("scratch_mib"),
        "postgres_tmp_mib": launch.get("postgres_tmp_mib"),
        "postgres_long_snapshot": launch.get("postgres_long_snapshot", False),
        "tested_source_sha256": launch.get("source_sha256"),
        "calls": row["successful_calls"], "active_calls_avg": row["active_avg"], "caps": row["caps_observed"],
        "ng_packets": packets, "ng_packets_per_second": packets / cpu["allocated_wall_s"],
        "cpu_us_per_packet": 1e6 * cpu["rtpengine_process_cpu_s"] / packets,
        "sbc_cpu_us_per_packet": 1e6 * cpu["sbc_process_cpu_s"] / packets,
        "sipp_cpu_us_per_ng_packet": 1e6 * cpu["sipp_process_cpu_s"] / packets,
        "container_cpu_us_per_ng_packet": usage / packets,
        "container_cpu_s": usage / 1e6,
        "container_cpu_cores_avg": usage / 1e6 / cpu["allocated_wall_s"],
        "container_mem_peak_sampled_mib": container["memory_current_peak_bytes"] / 2**20,
        "rtpengine_core_pct": cpu["rtpengine_process_core_avg_pct"],
        "host_selected_busy_pct": cpu["host_selected_avg_busy_pct"], "rss_mib": row["sbc_rss_peak_mb"],
        "sip_p99_ms": row["setup_p99_ms"], "rtp_p99_ms": row["rtp_forward_delay_p99_ms"],
        "ingress_jitter_max_ms": row["rtp_uac_to_sbc_jitter_max_ms"],
    }, identity


def compare(arms):
    (first, first_identity), (second, second_identity) = arms
    differences = sorted(key for key in first_identity if first_identity[key] != second_identity[key])
    if differences:
        raise ValueError(f"perfis diferentes entre as rodadas: {', '.join(differences)}")
    for field in ("docker_image", "tested_source_sha256"):
        if field in first and field in second and first[field] is not None and second[field] is not None:
            if first[field] != second[field]:
                raise ValueError(f"proveniência diferente entre as rodadas: {field}")
    if first.get("postgres_image") != second.get("postgres_image"):
        raise ValueError("proveniência diferente entre as rodadas: postgres_image")
    if first.get("scratch_mib") != second.get("scratch_mib"):
        raise ValueError("proveniência diferente entre as rodadas: scratch_mib")
    if first.get("postgres_tmp_mib") != second.get("postgres_tmp_mib"):
        raise ValueError("proveniência diferente entre as rodadas: postgres_tmp_mib")
    if first.get("postgres_long_snapshot", False) != second.get("postgres_long_snapshot", False):
        raise ValueError("proveniência diferente entre as rodadas: postgres_long_snapshot")
    if {first["instances"], second["instances"]} not in ({1, 2}, {1, 4}):
        raise ValueError("o par exige o controle 1×4 e uma candidata 2×2 ou 4×1")
    if datetime.fromisoformat(first["end"]) > datetime.fromisoformat(second["start"]):
        raise ValueError("rodadas sobrepostas ou fora de ordem cronológica")
    for field in ("active_calls_avg", "caps", "ng_packets_per_second"):
        if abs(first[field] / second[field] - 1) > 0.01:
            raise ValueError(f"diferença superior a 1% na carga entregue: {field}")
    control, candidate = sorted((first, second), key=lambda row: row["instances"])
    return 100 * (candidate["cpu_us_per_packet"] / control["cpu_us_per_packet"] - 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audits", nargs="+", type=Path, help="um diretório audit.* ou dois em ordem cronológica")
    parser.add_argument("--require-host-coverage", action="store_true",
                        help="exige observações do host antes, durante e depois da janela sustentada")
    parser.add_argument("--require-clock", action="store_true",
                        help="exige replay monotônico vinculado ao PCAP original em cada braço")
    args = parser.parse_args()
    if len(args.audits) not in (1, 2):
        parser.error("use um braço para revisar CPU/NG ou dois para comparar topologias")
    try:
        arms = [inspect(path.resolve(), require_host_coverage=args.require_host_coverage, require_clock=args.require_clock)
                for path in args.audits]
        native = arms[0][1]["environment_kind"] == "native-wsl2"
        report = {
            "scope": "native_wsl2_loopback_exploratory" if native else "docker_loopback_exploratory",
            "cpu_counter_scope": (
                "process_ticks_native_trial_cgroup_and_guest_vcpu_counters" if native
                else "process_ticks_container_cgroup_and_guest_vcpu_counters"
            ),
            "arms": [row for row, _ in arms],
        }
        if len(arms) == 2:
            control, candidate = sorted(report["arms"], key=lambda row: row["instances"])
            prefix = "dual" if candidate["instances"] == 2 else "candidate"
            report[f"{prefix}_cpu_delta_percent"] = compare(arms)
            report[f"{prefix}_minus_control_selected_busy_pp"] = (
                candidate["host_selected_busy_pct"] - control["host_selected_busy_pct"]
            )
            report[f"{prefix}_minus_control_sipp_cpu_us_per_ng_packet"] = (
                candidate["sipp_cpu_us_per_ng_packet"] - control["sipp_cpu_us_per_ng_packet"]
            )
            report[f"{prefix}_container_cpu_per_packet_delta_percent"] = 100 * (
                candidate["container_cpu_us_per_ng_packet"] / control["container_cpu_us_per_ng_packet"] - 1
            )
            report[f"{prefix}_sbc_cpu_per_packet_delta_percent"] = 100 * (
                candidate["sbc_cpu_us_per_packet"] / control["sbc_cpu_us_per_packet"] - 1
            )
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
