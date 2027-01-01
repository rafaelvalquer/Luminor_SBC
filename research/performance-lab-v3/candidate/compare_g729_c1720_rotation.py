import argparse
from hashlib import sha256
import json
from pathlib import Path

from audit_docker_pair import reject_observed_host_contention


def keyed(record, keys):
    return {key: record[key] for key in keys.split()}


def verify_console_timing_replay(replay, result, result_sha256):
    """Qualifica somente a comparação de horários quando o replay tradicional diverge."""
    calls = result["metrics_row"]["successful_calls"]
    capture = replay.get("original_capture_binding", {})
    lifecycle = replay.get("lifecycle", {})
    cdr = replay.get("cdr_origins", {})
    drain = result["drain"]
    if (not result["p4_full_services"]["console"].get("phase_timing")
            or result.get("capacity_eligible") is not False
            or replay.get("status") != "PASS" or replay.get("scope") != "p4_sip_ng_lifecycle_monotonic_only"
            or replay.get("mode") != result["mode"] or replay.get("recorded_classification") != result["classification"]
            or replay.get("result_sha256") != result_sha256 or capture.get("status") != "PASS"
            or capture.get("capture_sha256") != result["capture_file"]["sha256"]
            or lifecycle.get("complete") is not True or lifecycle.get("confirmed_operations") != calls * 3
            or lifecycle.get("sip_legs_with_bye_200") != calls * 2
            or lifecycle.get("calls_by_shard") != result["schedule"]["calls_per_shard"]
            or cdr.get("status") != "PASS" or cdr.get("calls") != calls
            or drain.get("ng_calls_after_bye_list_complete") is not True or drain.get("ng_calls_after_bye") != 0):
        raise ValueError("O replay SIP/NG e CDR não está vinculado à rodada diagnóstica.")


def inspect_run(root, cpus, *, rotated=False, console_delay_s=None, sip_ng_replay=None, api_cpu=None):
    for marker in ("docker-control-interrupted.json", "invalidated-host-observation.txt"):
        if (root / marker).exists():
            raise ValueError(f"{root.name}: execução invalidada ({marker})")
    inputs = dict(line.split(maxsplit=1) for line in (root / "native-inputs.txt").read_text().splitlines())
    expected_rotation = "2" if rotated else None
    if inputs.get("p4_relay_cpu_rotation") != expected_rotation:
        raise ValueError("Declaração de afinidade divergente")
    expected_delay = str(console_delay_s) if console_delay_s is not None else None
    if inputs.get("p4_console_delay_s") != expected_delay:
        raise ValueError("Declaração de fase do Console divergente")
    if inputs.get("p4_management_api_cpu") != (str(api_cpu) if api_cpu is not None else None):
        raise ValueError("Declaração de afinidade da Management API divergente")
    raw = (root / "bridge/result.json").read_bytes()
    digest = sha256(raw).hexdigest()
    if f"{digest}  result.json" not in (root / "bridge/manifest.sha256").read_text().splitlines():
        raise ValueError("Hash do resultado divergente")
    result = json.loads(raw)
    params = result["parameters"]
    if (result["machine"], result["mode"], params["target_calls"], params["caps"], params["window_s"]) != (
        "ryzen-wsl2-native", "passthrough_g729", 1720, 10, 300,
    ):
        raise ValueError("Perfil divergente")
    if result.get("p4_relay_cpu_rotation") != (2 if rotated else None):
        raise ValueError("Rotação ausente ou inesperada no resultado")
    if result.get("p4_console_delay_s") != console_delay_s:
        raise ValueError("Fase do Console ausente ou inesperada no resultado")
    if result.get("p4_management_api_cpu") != api_cpu:
        raise ValueError("Afinidade de Management API não corresponde ao perfil")
    if (rotated or console_delay_s is not None or api_cpu is not None) and result.get("capacity_eligible") is not False:
        raise ValueError("Resultado diagnóstico exige exclusão explícita da capacidade")

    for external, prefix in ((False, "native"), (True, "native-external")):
        reject_observed_host_contention(root / f"{prefix}-host-observations.tsv", result["window"],
                                        require_coverage=True, native=True, external=external)
    p4 = result["p4"]
    if not p4["topology_verified"]:
        raise ValueError("Topologia não verificada")
    if sip_ng_replay is not None:
        verify_console_timing_replay(sip_ng_replay, result, digest)
    elif not p4["counters_verified"]:
        raise ValueError("Contadores não verificados")
    layout = []
    for shard, (daemon, cpu) in enumerate(zip(p4["daemons"], cpus, strict=True)):
        port = str(22250 + shard)
        if str(daemon["ng_port"]) != port or daemon["cpus"] != [cpu]:
            raise ValueError(f"Mapa NG/CPU divergente no shard {shard}")
        for phase in ("startup", "sustained"):
            if [poller["cpus"] for poller in p4[phase][port]["pollers"]] != [[cpu]]:
                raise ValueError(f"Afinidade efetiva divergente em {phase} na porta {port}")
        layout.append(keyed(daemon, "set_id ng_port port_min port_max"))

    services = result["p4_full_services"]
    if api_cpu is not None:
        checks = services["management_api_cpu_checks"]
        phases = ("startup", "console_start", "console_complete", "window_end")
        if (services.get("management_api_cpu") != api_cpu or set(checks) != set(phases)
                or any(checks[phase]["cpus"] != [api_cpu] or checks[phase]["threads"] <= 0 for phase in phases)):
            raise ValueError("Afinidade efetiva da API não comprovada em todas as fases")
        event_times = [checks[phase]["epoch"] for phase in phases]
        window_end = result["window"]["end_epoch"]
        if event_times != sorted(event_times) or not window_end - 2 <= event_times[-1] <= window_end:
            raise ValueError("Verificação de afinidade da API fora das fases previstas")
    identity = {
        "parameters": params,
        "inputs": keyed(inputs, "rootfs_packages_sha256 rc1_mi_datagram_sha256"),
        "binaries": result["hashes_inputs"],
        "layout": layout,
        "p4": keyed(p4, "loaded_runtime selection ingress_trunk_sets calls_target_by_ng_port"),
        "services": keyed(services, "component_sha256 web_sha256 cdr_nice"),
    }
    window_start = result["window"]["start_epoch"]
    console_start = services["console_start_epoch"] - window_start
    console_end = services["console_seen_by_epoch"] - window_start
    samples = []
    for capture, audit in zip(result["rtp_samples"], p4["media_audits"], strict=True):
        if (not capture["available"] or capture["packet_cap_hit"] or capture["capture_log_dropped"] != "0 packets dropped by kernel"
                or len(audit["rows"]) != 8):
            raise ValueError("Recorte incompleto ou com descarte")
        rows = []
        for row in audit["rows"]:
            counts = keyed(row, "payload_mismatches time_inversions ingress_only egress_only "
                                 "duplicate_ingress_candidates duplicate_egress_candidates")
            if any(counts.values()):
                raise ValueError(f"Falha de integridade no shard {row['shard']}: {counts}")
            rows.append({
                **keyed(row, "shard direction matched"),
                "cpu": cpus[row["shard"]],
                **keyed(row["stream_delays"], "minimum_pairs_per_ssrc evaluated_ssrcs "
                        "ssrcs_with_p95_above_5ms distribution_of_ssrc_p95_ms"),
            })
        if {(row["shard"], row["direction"]) for row in rows} != {
            (shard, direction) for shard in range(4) for direction in ("forward", "reverse")
        }:
            raise ValueError("Recorte não tem as duas direções de todos os shards")
        samples.append({
            "start_offset_s": round(capture["start_epoch"] - window_start, 3),
            "directional_rtp_p99_ms": {
                direction: delay["p99"] for direction, delay in capture["forwarding_delay_by_direction_ms"].items()
            },
            "media_audit_complete": audit["complete"],
            "rows": rows,
        })
    if len(samples) != 3:
        raise ValueError("O perfil requer três recortes RTP")

    if console_delay_s is not None:
        second_start = result["rtp_samples"][1]["start_epoch"] - window_start
        second_end = result["rtp_samples"][1]["end_epoch"] - window_start
        if not (console_delay_s <= console_start < second_start < console_end <= params["window_s"]
                and second_end > second_start):
            raise ValueError("Canário deslocado não cruzou o início do segundo recorte")
    return identity, {
        "run": root.name,
        "revision": inputs["revision"],
        "result_sha256": digest,
        "classification": result["classification"],
        "raw_counters_verified": p4["counters_verified"],
        "diagnostic_sip_ng_replay": sip_ng_replay is not None,
        "console_start_offset_s": round(console_start, 3),
        "console_seen_offset_s": round(console_end, 3),
        "cpu_order": cpus,
        "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description="Contraprovas diagnósticas G.729 c1720 de afinidade ou fase do Console")
    parser.add_argument("control", type=Path)
    parser.add_argument("diagnostic", type=Path)
    parser.add_argument("--console-delay", action="store_true", help="compara o canário deslocado para +148 s")
    args = parser.parse_args()
    original_cpus = [16, 18, 20, 22]
    control_identity, control = inspect_run(args.control, original_cpus)
    if args.console_delay:
        diagnostic_identity, diagnostic = inspect_run(args.diagnostic, original_cpus, console_delay_s=148)
        label = "console_delay"
    else:
        diagnostic_identity, diagnostic = inspect_run(args.diagnostic, [20, 22, 16, 18], rotated=True)
        label = "rotation"
    if control_identity != diagnostic_identity:
        differences = [key for key, value in control_identity.items() if diagnostic_identity[key] != value]
        raise ValueError(f"Identidades incompatíveis: {', '.join(differences)}")
    print(json.dumps({"capacity_eligible": False, "control": control, label: diagnostic}, indent=2))


if __name__ == "__main__":
    main()
