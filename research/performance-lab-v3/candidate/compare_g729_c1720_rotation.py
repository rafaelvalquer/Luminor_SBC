import argparse
from hashlib import sha256
import json
from pathlib import Path

from audit_docker_pair import reject_observed_host_contention


def keyed(record, keys):
    return {key: record[key] for key in keys.split()}


def inspect_run(root, cpus, *, rotated):
    for marker in ("docker-control-interrupted.json", "invalidated-host-observation.txt"):
        if (root / marker).exists():
            raise ValueError(f"{root.name}: execução invalidada ({marker})")
    inputs = dict(line.split(maxsplit=1) for line in (root / "native-inputs.txt").read_text().splitlines())
    expected_rotation = "2" if rotated else None
    if inputs.get("p4_relay_cpu_rotation") != expected_rotation:
        raise ValueError("Declaração de afinidade divergente")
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
    if rotated and result.get("capacity_eligible") is not False:
        raise ValueError("Resultado rotacionado exige exclusão explícita da capacidade")

    for external, prefix in ((False, "native"), (True, "native-external")):
        reject_observed_host_contention(root / f"{prefix}-host-observations.tsv", result["window"],
                                        require_coverage=True, native=True, external=external)
    p4 = result["p4"]
    if not p4["topology_verified"] or not p4["counters_verified"]:
        raise ValueError("Topologia ou contadores não verificados")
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
    identity = {
        "parameters": params,
        "inputs": keyed(inputs, "rootfs_packages_sha256 rc1_mi_datagram_sha256"),
        "binaries": result["hashes_inputs"],
        "layout": layout,
        "p4": keyed(p4, "loaded_runtime selection ingress_trunk_sets calls_target_by_ng_port"),
        "services": keyed(services, "component_sha256 web_sha256 cdr_nice"),
    }
    window_start = result["window"]["start_epoch"]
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

    return identity, {
        "run": root.name,
        "revision": inputs["revision"],
        "result_sha256": digest,
        "classification": result["classification"],
        "console_start_offset_s": round(services["console_start_epoch"] - window_start, 3),
        "cpu_order": cpus,
        "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description="Contraprova diagnóstica G.729 c1720 de distribuição RTP por CPU")
    parser.add_argument("control", type=Path)
    parser.add_argument("rotation", type=Path)
    args = parser.parse_args()
    control_identity, control = inspect_run(args.control, [16, 18, 20, 22], rotated=False)
    rotation_identity, rotation = inspect_run(args.rotation, [20, 22, 16, 18], rotated=True)
    if control_identity != rotation_identity:
        differences = [key for key, value in control_identity.items() if rotation_identity[key] != value]
        raise ValueError(f"Identidades incompatíveis: {', '.join(differences)}")
    print(json.dumps({"capacity_eligible": False, "control": control, "rotation": rotation}, indent=2))


if __name__ == "__main__":
    main()
