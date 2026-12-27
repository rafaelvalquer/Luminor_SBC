#!/usr/bin/env python3
"""Compara um par Bridge Docker com coleta SIP/NG ligada e reservada."""

import argparse
import json
from pathlib import Path
import sys

from audit_docker_pair import inspect, read_json
from run import digest


CPU_METRICS = ("cpu_us_per_packet", "sipp_cpu_us_per_ng_packet", "container_cpu_us_per_ng_packet")
METRICS = CPU_METRICS + ("container_cpu_s", "rss_mib", "sip_p99_ms", "rtp_p99_ms", "ingress_jitter_max_ms")


def compare(active_path, reserve_path):
    active, active_identity = inspect(active_path)
    reserve, reserve_identity = inspect(reserve_path)
    if active_identity != reserve_identity or active["mode"] != "bridge":
        raise ValueError("Os perfis Bridge usados não são equivalentes.")
    for key in ("docker_image", "tested_source_sha256", "calls", "caps", "instances"):
        if active[key] != reserve[key]:
            raise ValueError(f"Braços divergentes em {key}.")
    if active["start"] < reserve["end"] and reserve["start"] < active["end"]:
        raise ValueError("O par precisa ser executado em série.")
    first, second = active_path.parent, reserve_path.parent
    launch_active = read_json(first / "launch-profile.json")
    launch_reserve = read_json(second / "launch-profile.json")
    if (launch_active.pop("clock_control"), launch_reserve.pop("clock_control")) != ("active", "reserve"):
        raise ValueError("Configuração do sidecar não confere.")
    launch_active.pop("revision")
    launch_reserve.pop("revision")
    if launch_active != launch_reserve or (second / "clock-control").exists():
        raise ValueError("O controle precisa reservar os mesmos recursos e dispensar o sidecar.")
    report = first / "clock-control/protocol-report.json"
    control = read_json(report)
    if control["status"] != "PASS" or control["scope"] != "sip_ng_control_only":
        raise ValueError("O sidecar exige aprovação na auditoria monotônica.")
    for name in ("monotonic.bin", "wall.pcap", "tcpdump.log"):
        if digest(report.parent / name) != control["inputs_sha256"][name]:
            raise ValueError(f"Artefato de controle divergente: {name}.")
    order = ["active", "reserve"] if active["start"] < reserve["start"] else ["reserve", "active"]
    return {
        "status": "PASS_ONE_EXPLORATORY_PAIR", "order": order, "active": active, "reserve": reserve,
        "sidecar_sha256": digest(report), "sidecar_packets": control["packets"],
        "active_minus_reserve": {key: active[key] - reserve[key] for key in METRICS},
        "cpu_percent_change": {key: 100 * (active[key] / reserve[key] - 1) for key in CPU_METRICS},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("active", type=Path, help="diretório de auditoria do braço instrumentado")
    parser.add_argument("reserve", type=Path, help="diretório de auditoria do controle")
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.active, args.reserve), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
