#!/usr/bin/env python3
"""Compara a espera dos pollers no primeiro recorte RTP de dois braços diagnósticos."""

import argparse
import hashlib
import json
from pathlib import Path


def read_json(path):
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def observe(directory, audit_path, rotate):
    profile, profile_hash = read_json(directory / "launch-profile.json")
    if (profile["sched_diagnostic"] is not True or profile["rotate_relay_cpus"] is not rotate
            or (profile["mode"], profile["instances"], profile["caps"]) != ("bridge", 4, 10)):
        raise ValueError("Perfil incompatível com o braço diagnóstico esperado")
    result, result_hash = read_json(directory / "bridge/result.json")
    meta, meta_hash = read_json(directory / "bridge/bridge-sched-meta.json")
    audit, audit_hash = read_json(audit_path)
    inputs = audit["inputs_sha256"]
    if inputs["result.json"] != result_hash or inputs["bridge-sched-meta.json"] != meta_hash:
        raise ValueError("Relatório de escalonamento pertence a outra rodada")
    capture = result["rtp_samples"][0]["capture_file"]
    name = capture["path"]
    if Path(name).name != name or inputs[name] != capture["sha256"]:
        raise ValueError("Vínculo do relatório com o primeiro PCAP é inválido")
    with (directory / "bridge/bridge-sched-trace.txt").open("rb") as trace:
        if hashlib.file_digest(trace, "sha256").hexdigest() != inputs["bridge-sched-trace.txt"]:
            raise ValueError("Trace de escalonamento diverge do relatório")

    p4 = result["p4"]
    if p4["topology_verified"] is not True:
        raise ValueError("Topologia efetiva não qualificada pelo executor")
    window = audit["windows"]["first_rtp_sample"]
    if window["status"] != "PASS":
        raise ValueError("Recorte RTP sem prova de cobertura de escalonamento")
    rows = []
    arguments = {}
    for daemon in p4["daemons"]:
        port = daemon["ng_port"]
        cpu, = daemon["cpus"]
        start = p4["startup"][str(port)]
        sustained = p4["sustained"][str(port)]
        if start["argv"] != sustained["argv"] or start["pollers"] != sustained["pollers"]:
            raise ValueError(f"Topologia do poller mudou em NG {port}")
        arguments[str(port)] = sustained["argv"]
        poller, = sustained["pollers"]
        if poller["cpus"] != [cpu]:
            raise ValueError(f"Afinidade efetiva diverge em NG {port}")
        thread, = (task for task in window["tasks"] if task.get("ng_port") == port
                   and task["local_tid"] == poller["tid"] and task["comm"] == "poller")
        if thread["cpus_observed"] != [cpu] or thread["cpu_changes_between_dispatches"] != 0:
            raise ValueError(f"Trace não comprova execução na CPU planejada em NG {port}")
        rows.append({"ng_port": port, "vcpu": cpu, "host_tid": thread["host_tid"],
                     "dispatches": thread["dispatches"], "runnable_wait": thread["runnable_wait"]})
    topology = {
        "daemons": [{key: value for key, value in daemon.items() if key != "cpus"} for daemon in p4["daemons"]],
        "trunk_sets": p4["ingress_trunk_sets"],
        "targets": p4["calls_target_by_ng_port"],
        "runtime": p4["loaded_runtime"],
        "services": result["p4_full_services"]["component_sha256"],
        "web": result["p4_full_services"]["web_sha256"],
        "argv": arguments,
    }
    same_profile = {key: value for key, value in profile.items() if key != "rotate_relay_cpus"}
    summary = {
        "scope": "first_rtp_sample",
        "inputs_sha256": {"profile": profile_hash, "result": result_hash, "sched_audit": audit_hash},
        "executor_classification": result["classification"],
        "first_rtp_capture_sha256": inputs[name],
        "window_uncertainty_ns": window["window_boundary_uncertainty_ns"],
        "pollers": rows,
    }
    return same_profile, topology, meta["boot_id"], summary


def compare(control, control_audit, rotated, rotated_audit):
    a_profile, a_layout, a_boot, a = observe(control, control_audit, False)
    b_profile, b_layout, b_boot, b = observe(rotated, rotated_audit, True)
    if a_profile != b_profile or a_layout != b_layout or a_boot != b_boot:
        raise ValueError("Os braços divergem em perfil, topologia de mídia ou boot")
    cpus_a = [row["vcpu"] for row in a["pollers"]]
    cpus_b = [row["vcpu"] for row in b["pollers"]]
    if len(set(cpus_a)) != 4 or cpus_b != cpus_a[1:] + cpus_a[:1]:
        raise ValueError("O mapeamento observado não é a rotação de quatro CPUs esperada")
    return {"scope": "diagnostic_only", "control": a, "rotated": b}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("control", "control_audit", "rotated", "rotated_audit"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.control, args.control_audit, args.rotated, args.rotated_audit), indent=2))


if __name__ == "__main__":
    main()
