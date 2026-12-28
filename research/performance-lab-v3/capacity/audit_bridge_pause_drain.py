#!/usr/bin/env python3
"""Mede a drenagem RTP após uma pausa delimitada por dois quadros de egresso."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "regression-tests"))
from audit_pcma_payload import SBC_IP, _ipv4_udp, _iter_pcap, rtp_frame


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def audit(result_path, sample_number, ng_port, first_frame, last_frame):
    result = json.loads(result_path.read_bytes())
    samples = result["rtp_samples"]
    if not 1 <= sample_number <= len(samples) or not 0 < first_frame < last_frame:
        raise ValueError("Recorte ou numeração dos quadros inválidos")
    sample = samples[sample_number - 1]
    record = sample["capture_file"]
    if (not sample["available"] or sample["packet_cap_hit"]
            or sample["capture_log_dropped"] != "0 packets dropped by kernel"
            or Path(record["path"]).name != record["path"]):
        raise ValueError("Recorte indisponível, truncado ou com descarte")
    capture = result_path.parent / record["path"]
    fingerprint = digest(capture)
    if fingerprint != record["sha256"] or capture.stat().st_size != record["bytes"]:
        raise ValueError("PCAP diverge do resultado da rodada")

    p4 = result["p4"]
    ports = {daemon["set_id"]: daemon["ng_port"] for daemon in p4["daemons"]}
    legs = {}
    neighboring_egress = {}
    for shard in result["parameters"]["shards"]:
        index = shard["index"]
        port = ports[p4["ingress_trunk_sets"][f"pbx_{index}"]]
        caller, callee = shard["uac_ip"], shard["uas_ip"]
        if port != ng_port:
            neighboring_egress[SBC_IP, caller] = port
            neighboring_egress[SBC_IP, callee] = port
            continue
        legs[caller, SBC_IP] = index, "forward", "ingress"
        legs[SBC_IP, callee] = index, "forward", "egress"
        legs[callee, SBC_IP] = index, "reverse", "ingress"
        legs[SBC_IP, caller] = index, "reverse", "egress"
    if not legs:
        raise ValueError("Porta NG sem shards no resultado")

    left, right = (round(at * 1_000_000) for at in sample["payload_window_epoch"])
    ingress = defaultdict(dict)
    egress = {}
    boundaries = {}
    neighboring_egress_times = defaultdict(list)
    for frame, (at, raw, link) in enumerate(_iter_pcap(capture, strict_records=True), 1):
        udp = _ipv4_udp(raw, link)
        if udp is None:
            continue
        leg = legs.get(udp[:2])
        nearby_port = neighboring_egress.get(udp[:2])
        if leg is None and nearby_port is None:
            continue
        rtp = rtp_frame(udp[4])
        if rtp is None:
            continue
        identity, payload = rtp
        at_us = round(at * 1_000_000)
        if leg is None:
            neighboring_egress_times[nearby_port].append(at_us)
            continue
        key = (*leg[:2], identity)
        if leg[2] == "ingress":
            ingress[key][frame] = at_us, payload
        else:
            egress[frame] = at_us, key, payload
            if frame in (first_frame, last_frame):
                boundaries[frame] = at_us
    if len(boundaries) != 2:
        raise ValueError("Quadros não pertencem ao egresso da instância")
    start, stop = boundaries[first_frame], boundaries[last_frame]
    if not left <= start < stop < right or any(start < at_us < stop for at_us, _, _ in egress.values()):
        raise ValueError("Intervalo com egresso intermediário ou fora da janela")

    arrivals = {}
    boundary_order_differences = 0
    for key, frames in ingress.items():
        for frame, (at_us, payload) in frames.items():
            in_window = start < at_us < stop
            boundary_order_differences += in_window != (first_frame < frame < last_frame)
            if in_window:
                if len(frames) != 1:
                    raise ValueError("Ingresso RTP ambíguo")
                arrivals[key] = (at_us, payload)
    if not arrivals:
        raise ValueError("Nenhum ingresso da instância durante a pausa")

    drained = {}
    for frame, (at_us, key, payload) in egress.items():
        if key not in arrivals:
            continue
        if not stop <= at_us < right or payload != arrivals[key][1] or key in drained:
            raise ValueError(f"Egresso inválido ou ambíguo no quadro {frame}")
        drained[key] = at_us - stop
    if drained.keys() != arrivals.keys():
        raise ValueError("Recorte insuficiente para observar a drenagem da coorte")
    delays = sorted(drained.values())
    return {
        "run_id": result["run_id"],
        "result_sha256": digest(result_path),
        "ng_port": ng_port,
        "capture": capture.name,
        "capture_sha256": fingerprint,
        "egress_frames": [first_frame, last_frame],
        "egress_window_epoch_ns": [start * 1_000, stop * 1_000],
        "egress_gap_us": stop - start,
        "arrivals": len(arrivals),
        "first_ingress_after_last_egress_us": min(at for at, _ in arrivals.values()) - start,
        "neighboring_egress_during_pause": {
            str(port): sum(start < at < stop for at in neighboring_egress_times[port])
            for port in sorted(set(neighboring_egress.values()))
        },
        "ingress_boundary_order_differences": boundary_order_differences,
        "arrivals_by_shard_direction": dict(sorted(Counter(f"{s}/{d}" for s, d, _ in arrivals).items())),
        "drain_after_first_egress_us": {
            f"p{p}": delays[(len(delays) * p + 99) // 100 - 1] for p in (50, 95, 100)
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    for name in ("sample", "ng_port", "first_frame", "last_frame"):
        parser.add_argument(name, type=int)
    args = parser.parse_args()
    print(json.dumps(audit(args.result, args.sample, args.ng_port, args.first_frame, args.last_frame), indent=2))


if __name__ == "__main__":
    main()
