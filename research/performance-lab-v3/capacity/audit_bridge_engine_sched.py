#!/usr/bin/env python3
"""Resume o escalonamento das engines na janela Bridge e no atraso SIP observado."""

import argparse
from bisect import bisect_left, bisect_right
from decimal import Decimal
from hashlib import file_digest
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from audit_virtio_sched_trace import analyze, clock_window


def verify_roster(meta, p4=None):
    engines = meta["engines"]
    if set(engines) != {"opensips", "rtpengine"} or len(engines["opensips"]) < 2:
        raise ValueError("Mapa sem a árvore de processos OpenSIPS e o RTPengine.")
    expected = {
        (role, process["local_pid"], task["local_tid"], task["start_ticks"], task["comm"])
        for role, processes in engines.items()
        for process in processes
        for task in process["tasks"]
    }
    observed = {(task["role"], task["process_pid"], task["local_tid"], task["start_ticks"], task["comm"])
                for task in meta["tasks"]}
    if len(observed) != len(meta["tasks"]) or observed != expected:
        raise ValueError("Mapa de TIDs não corresponde à árvore de processos registrada.")
    if p4 is None:
        return set()
    roots = p4["processes"]
    expected_ports = {str(daemon["ng_port"]) for daemon in p4["daemons"]}
    expected_roots = {tuple(root) for root in roots.values()}
    observed_roots = {(root["local_pid"], root["start_ticks"]) for root in engines["rtpengine"]}
    ports_by_pid = {str(pid): int(port) for port, (pid, _) in roots.items()}
    if (not expected_ports or set(roots) != expected_ports
            or len(ports_by_pid) != len(expected_ports) or len(expected_roots) != len(expected_ports)
            or len(observed_roots) != len(engines["rtpengine"])
            or observed_roots != expected_roots or meta.get("relay_ports") != ports_by_pid
            or any(task.get("ng_port") != ports_by_pid[str(task["process_pid"])]
                   for task in meta["tasks"] if task["role"] == "rtpengine")):
        raise ValueError("Mapa de portas NG ou gerações diverge dos daemons P4 registrados.")
    return set(ports_by_pid.values())


def bounded_coverage(meta):
    offset, duration = meta["sampling_plan_s"]
    sampling = meta["sampling"]
    if (sampling["complete"] is not True
            or sampling["target_start_ns"] != sampling["armed_ns"] + round(offset * 1e9)
            or sampling["target_end_ns"] != sampling["tracing_on_ns"] + round(duration * 1e9)
            or not sampling["target_start_ns"] <= sampling["tracing_on_ns"] < sampling["target_end_ns"]
            <= meta["tracing_end_ns"]):
        raise ValueError("A execução não completou o plano da janela de escalonamento.")
    anchors = meta["anchors"]
    covered = ((Decimal(anchors[0]["wall_ns"]) + 5_000_000) / 1_000_000_000,
               (Decimal(anchors[-1]["wall_ns"]) - 5_000_000) / 1_000_000_000)
    if covered[0] >= covered[1]:
        raise ValueError("A janela limitada ficou sem cobertura de relógio.")
    return covered


def rtp_window_for_sample(run, result, covered, sample_number):
    attempts = result["rtp_capture_attempts"]
    if covered is None or not attempts:
        raise ValueError("Rastreio P4 sem fatia de escalonamento ou recorte RTP.")
    if type(sample_number) is not int or not 1 <= sample_number <= len(attempts):
        raise ValueError("Número do recorte RTP fora da rodada.")
    attempt = attempts[sample_number - 1]
    name = attempt["path"]
    if not name or Path(name).name != name:
        raise ValueError("Arquivo de recorte RTP fora da rodada.")
    samples = [sample for sample in result["rtp_samples"]
               if (sample.get("capture_file") or {}).get("path") == name]
    if len(samples) != 1 or sum(row["path"] == name for row in attempts) != 1:
        raise ValueError(f"Recorte RTP {sample_number} sem análise única.")
    sample = samples[0]
    capture = sample["capture_file"]
    path = run / name
    with path.open("rb") as stream:
        fingerprint = file_digest(stream, "sha256").hexdigest()
    if (not sample.get("available") or sample.get("packet_cap_hit")
            or attempt.get("exit_status") != 0
            or fingerprint != capture["sha256"] or path.stat().st_size != capture["bytes"]
            or sample["capture_log_dropped"] != "0 packets dropped by kernel"):
        raise ValueError("Recorte RTP P4 divergente, incompleto ou com descarte.")
    left, right = (Decimal(str(value)) for value in sample["payload_window_epoch"])
    captured_from, captured_until = (Decimal(str(attempt[key])) for key in ("start", "end"))
    if not covered[0] <= captured_from <= left < right <= captured_until <= covered[1]:
        raise ValueError(f"Fatia de escalonamento não cobre integralmente o recorte RTP {sample_number}.")
    return (left, right), (captured_from, captured_until), (name, fingerprint)


def first_rtp_window(run, result, covered):
    return rtp_window_for_sample(run, result, covered, 1)


def anchors_covering_capture(anchors, capture):
    walls = [row["wall_ns"] for row in anchors]
    if any(a >= b for a, b in zip(walls, walls[1:])):
        raise ValueError("Ordem das âncoras de parede ambígua para recorte RTP.")
    start, stop = (value * 1_000_000_000 for value in capture)
    first = bisect_right(walls, start) - 1
    last = bisect_left(walls, stop)
    if first < 0 or last >= len(anchors):
        raise ValueError("Âncoras não cobrem a captura RTP.")
    return anchors[first:last + 1]


def g729_c2000_focus(run, result, meta, expected_ports, rtp_sample, ready_ng_port):
    profile = result.get("sched_diagnostic_profile")
    if profile is None and ready_ng_port is None:
        return
    if (profile != "g729-c2000" or result.get("clock_control_profile") != "passive-c2000"
            or result.get("machine") != "ryzen-wsl2-native" or result.get("mode") != "passthrough_g729"
            or result.get("bridge_sched_rtp_sample") != 1 or rtp_sample != 1
            or ready_ng_port not in {22250, 22252} or ready_ng_port not in expected_ports):
        raise ValueError("A seleção da NG exige o diagnóstico G.729 c2000 no primeiro recorte.")
    parameters = result["parameters"]
    if (parameters["target_calls"], parameters["window_s"], parameters["caps"], parameters["shard_count"]) != (2000, 300, 10, 4):
        raise ValueError("O diagnóstico de escalonamento diverge do perfil G.729 c2000 selado.")
    if (expected_ports != {22250, 22251, 22252, 22253}
            or parameters["sbc_cpus"] != [16, 18, 20, 22]
            or sorted(meta.get("occupancy_cpus", [])) != parameters["sbc_cpus"]):
        raise ValueError("O diagnóstico G.729 c2000 exige ocupação das quatro CPUs e os quatro daemons previstos.")
    parent = run.parent
    declarations = (parent / "native-inputs.txt").read_text().splitlines()
    if (declarations.count("sched_diagnostic_profile g729-c2000") != 1
            or declarations.count("clock_control_profile passive-c2000") != 1
            or (parent / "invalidated-host-observation.txt").exists()):
        raise ValueError("A revisão nativa ou a observação do host não autoriza a análise de escalonamento.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "candidate"))
    from audit_docker_pair import reject_observed_host_contention

    for name, external in (("native-host-observations.tsv", False),
                           ("native-external-host-observations.tsv", True)):
        reject_observed_host_contention(parent / name, result["window"], require_coverage=True,
                                        native=True, external=external)

    ledger = (run / "manifest.sha256").read_text().splitlines()
    for name in ("result.json", "bridge-sched-meta.json", "bridge-sched-trace.txt"):
        entries = [line for line in ledger if line.endswith(f"  {name}")]
        if entries != [f"{file_digest_path(run / name)}  {name}"]:
            raise ValueError(f"Hash de {name} diverge do manifesto do diagnóstico G.729.")


def correlate_trial_services(run, lab_tids, window, calibration, ready_ng_port):
    expected = run.parent / "native-service-tids.jsonl"
    if lab_tids.is_symlink() or lab_tids.resolve() != expected.resolve():
        raise ValueError("O inventário de TIDs deve pertencer à rodada G.729 rastreada.")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native-rtp"))
    from audit_p4_udp_wait import attribute_wait_occupants

    occupancy = window["cpu_occupancy"]
    waits = [wait for wait in occupancy["poller_longest_waits"] if wait["ng_port"] == ready_ng_port]
    selected = {**window, "cpu_occupancy": {**occupancy, "poller_longest_waits": waits}}
    with lab_tids.open(encoding="utf-8") as stream:
        snapshots = (json.loads(line) for line in stream)
        return attribute_wait_occupants(selected, snapshots, calibration)


def audit(run, setup=None, first_rtp_only=False, pause=None, *, rtp_sample=None, ready_ng_port=None, lab_tids=None):
    result_path = run / "result.json"
    metadata_path = run / "bridge-sched-meta.json"
    trace_path = run / "bridge-sched-trace.txt"
    result = json.loads(result_path.read_bytes())
    if result.get("bridge_engine_sched_diagnostic") is not True:
        raise ValueError("Rodada sem diagnóstico de escalonamento do Bridge.")
    meta = json.loads(metadata_path.read_bytes())
    expected_ports = verify_roster(meta, result.get("p4"))
    g729_c2000_focus(run, result, meta, expected_ports, rtp_sample, ready_ng_port)
    if lab_tids is not None and ready_ng_port is None:
        raise ValueError("A atribuição de TIDs dos serviços exige uma NG de diagnóstico G.729 c2000.")
    bounds = result["window"]
    windows = {"sustained": (bounds["start_epoch"], bounds["end_epoch"])}
    outside = []
    covered = None
    if meta.get("sampling_plan_s") is not None:
        covered = bounded_coverage(meta)
        windows = {"trace_slice": covered}
    restricted_rtp = first_rtp_only or rtp_sample is not None
    if restricted_rtp and (not expected_ports or setup is not None):
        raise ValueError("A análise restrita exige recorte RTP P4 e exclui a janela SIP.")
    if first_rtp_only and rtp_sample is not None:
        raise ValueError("Escolha apenas uma opção de seleção de recorte RTP.")
    selected_sample = result.get("bridge_sched_rtp_sample")
    if restricted_rtp and selected_sample is not None and selected_sample != (rtp_sample or 1):
        raise ValueError("Recorte RTP solicitado diverge do seletor da rodada.")
    if pause is not None and not restricted_rtp:
        raise ValueError("A pausa RTP exige análise restrita a um recorte.")
    input_sha256 = {}
    window_metadata = meta
    if expected_ports:
        sample_number = 1 if rtp_sample is None else rtp_sample
        rtp_window, capture_window, (name, hashed) = rtp_window_for_sample(run, result, covered, sample_number)
        window_name = "first_rtp_sample" if sample_number == 1 else f"rtp_sample_{sample_number}"
        input_sha256[name] = hashed
        if restricted_rtp:
            windows = {window_name: rtp_window}
            anchors = anchors_covering_capture(meta["anchors"], capture_window)
            window_metadata = {**meta, "anchors": anchors}
            if rtp_sample is not None:
                capture_start, capture_end = capture_window
                clock_window(anchors, {"host_window_start": capture_start, "host_window_end": capture_end},
                             meta["tracing_start_ns"], meta["tracing_end_ns"])
        else:
            windows[window_name] = rtp_window
    if pause is not None:
        pause_data = json.loads(pause.read_bytes())
        if (pause_data["ng_port"] not in expected_ports or pause_data["capture"] != name
                or pause_data["capture_sha256"] != hashed
                or pause_data["result_sha256"] != file_digest_path(result_path)
                or (ready_ng_port is not None and pause_data["ng_port"] != ready_ng_port)):
            raise ValueError("Pausa RTP pertence a outra instância, captura ou rodada.")
        start, stop = (Decimal(value) / 1_000_000_000 for value in pause_data["egress_window_epoch_ns"])
        if not rtp_window[0] <= start < stop <= rtp_window[1]:
            raise ValueError("Pausa fora da janela RTP rastreada.")
        input_sha256["pause_report"] = file_digest_path(pause)
        windows["rtp_egress_pause"] = (start, stop)
    if setup:
        sip = json.loads(setup.read_bytes())
        if sip["run_id"] != result["run_id"] or sip["sip_capture_sha256"] != result["capture_file"]["sha256"]:
            raise ValueError("Replay SIP de outra rodada.")
        example = sip["worst_examples"][0]
        if example["trying_ms"]:
            start, stop = Decimal(str(example["at"])), Decimal(str(example["at"])) + Decimal(str(example["trying_ms"])) / 1000
            if covered is None or covered[0] <= start < stop <= covered[1]:
                windows["worst_first_trying"] = (start, stop)
            else:
                outside.append("worst_first_trying")
    reports = {}
    udp_probe = result.get("bridge_udp_stage", {})
    g729_ng = ready_ng_port if ready_ng_port is not None else (
        udp_probe.get("ng_port") if udp_probe.get("codec") == "G729" else None
    )
    if ready_ng_port is None and g729_ng is not None and (g729_ng not in expected_ports or udp_probe["sample"] != 1):
        raise ValueError("A sonda G.729 não corresponde à amostra ou à instância rastreada.")
    for name, (start, stop) in windows.items():
        with trace_path.open(encoding="utf-8") as trace:
            collect_ready = g729_ng is not None and (
                name == "first_rtp_sample" or (ready_ng_port is not None and name == "rtp_egress_pause")
            )
            kwargs = {"ready_intervals_ng_port": g729_ng} if collect_ready else {}
            reports[name] = analyze(trace, window_metadata, {"host_window_start": start, "host_window_end": stop},
                                    **kwargs)
    main_window = next(iter(windows))
    observed_roles = {task["role"] for task in reports[main_window]["tasks"] if task["running"]["total_ns"] > 0}
    if observed_roles != set(meta["engines"]):
        raise ValueError("Falta atividade observada de uma engine na janela medida.")
    observed_ports = {task["ng_port"] for task in reports[main_window]["tasks"]
                      if "ng_port" in task and task["running"]["total_ns"] > 0}
    if observed_ports != expected_ports:
        raise ValueError("Falta atividade observada de um daemon RTPengine P4 na janela medida.")
    for path in (result_path, metadata_path, trace_path):
        input_sha256[path.name] = file_digest_path(path)
    occupants = {}
    if lab_tids is not None:
        occupants["longest_poller_wait_occupants"] = correlate_trial_services(
            run, lab_tids, reports["first_rtp_sample"], meta.get("diagnostic_service_tasks", []), ready_ng_port
        )
        input_sha256["native-service-tids.jsonl"] = file_digest_path(lab_tids)
    return {**occupants, "run_id": result["run_id"], "bridge_classification": result["classification"],
            **({"scope": "diagnostic_g729_c2000_sched", "capacity_eligible": False,
                "ready_ng_port": ready_ng_port} if ready_ng_port is not None else {}),
            "inputs_sha256": input_sha256,
            "first_rtp_only": first_rtp_only or rtp_sample == 1,
            **({"rtp_sample": rtp_sample} if rtp_sample is not None else {}),
            "sampling_plan_s": meta.get("sampling_plan_s"), "sampling": meta.get("sampling"),
            "outside_trace": outside, "windows": reports,
            **({"diagnostic_service_tasks": meta["diagnostic_service_tasks"]}
               if "diagnostic_service_tasks" in meta else {})}


def file_digest_path(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--sip-setup", type=Path)
    scope.add_argument("--first-rtp-only", action="store_true",
                       help="Valida apenas a janela RTP, com âncoras cobrindo também as guardas da captura.")
    scope.add_argument("--rtp-sample", type=int, metavar="N",
                       help="Valida somente o recorte RTP N (numeração a partir de 1) e suas guardas.")
    parser.add_argument("--pause-report", type=Path, help="Relatório da pausa no mesmo PCAP do recorte selecionado.")
    parser.add_argument("--ready-ng-port", type=int, choices=(22250, 22252),
                        help="Seleciona os intervalos de espera do poller no diagnóstico G.729 c2000.")
    parser.add_argument("--lab-tids", type=Path, help="Inventário de TIDs dos serviços da rodada G.729 c2000.")
    args = parser.parse_args()
    print(json.dumps(audit(args.trial, args.sip_setup, args.first_rtp_only, args.pause_report,
                           rtp_sample=args.rtp_sample, ready_ng_port=args.ready_ng_port,
                           lab_tids=args.lab_tids), indent=2))


if __name__ == "__main__":
    main()
