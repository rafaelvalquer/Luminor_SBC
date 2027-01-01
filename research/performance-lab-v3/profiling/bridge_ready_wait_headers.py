#!/usr/bin/env python3
"""Conta cabeçalhos PCMA durante as maiores esperas prontas dos pollers Bridge."""

import argparse
from collections import Counter
from hashlib import file_digest
import json
from pathlib import Path

from rtp_analysis import _ipv4_udp, _iter_pcap


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def replay(run, scheduler):
    report = json.loads(scheduler.read_bytes())
    window = report["windows"]["first_rtp_sample"]
    pcap = run / "bridge/rtp_sample.pcap"
    result = run / "bridge/result.json"
    inputs = {path.name: digest(path) for path in (pcap, result)}
    if (report["first_rtp_only"] is not True or window["status"] != "PASS"
            or any(report["inputs_sha256"][name] != sha for name, sha in inputs.items())):
        raise ValueError("O laudo de escalonamento não corresponde ao primeiro recorte")
    raw = json.loads(result.read_bytes())
    if raw["mode"] != "bridge":
        raise ValueError("Esta análise exige Bridge PCMA")
    daemons = {daemon["ng_port"]: daemon for daemon in raw["p4"]["daemons"]}
    offsets = [rt - mt for rt, mt in zip(
        window["window_host_realtime_ns"], window["window_host_monotonic_ns"], strict=True,
    )]
    uncertainty = max(window["window_boundary_uncertainty_ns"])
    margin = uncertainty + 1_000  # Folga para converter segundos float do leitor PCAP.
    waits = {}
    for wait in window["cpu_occupancy"]["poller_longest_waits"]:
        start, end = wait["window_monotonic_ns"]
        if wait["window_clipped"]:
            raise ValueError("A espera pronta deve caber no recorte")
        waits[wait["ng_port"]] = (start + max(offsets) + margin, end + min(offsets) - margin, end - start)
    if waits.keys() != daemons.keys():
        raise ValueError("Os pollers analisados divergem dos relays configurados")

    counts = Counter()
    for epoch, packet, link in _iter_pcap(pcap, strict_records=True):
        at = round(epoch * 1_000_000_000)
        active = [port for port, (lo, hi, _) in waits.items() if lo <= at < hi]
        if not active:
            continue
        udp = _ipv4_udp(packet, link)
        if udp is None:
            continue
        _, _, source, destination, payload, _ = udp
        if len(payload) < 12 or payload[0] >> 6 != 2 or payload[1] & 127 != 8:
            continue
        for port, relay in daemons.items():
            ingress = relay["port_min"] <= destination <= relay["port_max"]
            egress = relay["port_min"] <= source <= relay["port_max"]
            if ingress and egress:
                raise ValueError("Datagrama com origem e destino no mesmo pool RTP")
            if ingress or egress:
                for target in active:
                    counts[target, port, "in" if ingress else "out"] += 1

    return {
        "scope": "bridge_first_rtp_recut_ready_wait_overlap",
        "capacity_eligible": False,
        "inputs_sha256": {**inputs, scheduler.name: digest(scheduler)},
        "clock_uncertainty_ns": uncertainty,
        "windows": [{
            "ng_port": port,
            "ready_wait_ns": duration,
            "evaluated_interior_ns": max(0, hi - lo),
            "relay_ingress": counts[port, port, "in"] if hi > lo else None,
            "relay_egress": counts[port, port, "out"] if hi > lo else None,
            "other_relays_egress": sum(counts[port, other, "out"] for other in waits if other != port) if hi > lo else None,
        } for port, (lo, hi, duration) in waits.items()],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("scheduler_report", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.run, args.scheduler_report), indent=2))


if __name__ == "__main__":
    main()
