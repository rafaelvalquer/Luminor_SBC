#!/usr/bin/env python3
"""Compara payloads RTP observados nas duas pernas sem transcodificação."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from experiment import SBC_IP
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles
from scenarios import CODEC_PROFILE, P4_CODEC_BY_MODE as CODEC_BY_MODE, RTP_20MS_BYTES

FORMATS = {codec: (CODEC_PROFILE[codec]["pt"], size) for codec, size in RTP_20MS_BYTES.items()}


def rtp_frame(data, codec="PCMA"):
    payload_type, payload_bytes = FORMATS[codec]
    if len(data) < 12 or data[0] >> 6 != 2 or data[1] & 127 != payload_type:
        return None
    start = 12 + (data[0] & 15) * 4
    end = len(data)
    if data[0] & 16:
        if start + 4 > end:
            raise ValueError("extensão RTP incompleta")
        start += 4 + 4 * int.from_bytes(data[start + 2:start + 4], "big")
    if data[0] & 32:
        if data[-1] == 0:
            raise ValueError("padding RTP inválido")
        end -= data[-1]
    if end - start != payload_bytes:
        raise ValueError(f"{codec} sem {payload_bytes} bytes por pacote")
    return struct.unpack_from("!HII", data, 2), data[start:end]


def unmatched_positions(side, matched):
    bounds = {}
    for key in matched:
        at = side[key][0]
        start, end = bounds.get(key[2], (at, at))
        bounds[key[2]] = min(at, start), max(at, end)

    counts = {"inside_matched_span": 0, "outside_matched_span": 0, "without_matched_ssrc": 0}
    for key in side.keys() - matched:
        span = bounds.get(key[2])
        if span is None:
            counts["without_matched_ssrc"] += 1
        elif span[0] < side[key][0] < span[1]:
            counts["inside_matched_span"] += 1
        else:
            counts["outside_matched_span"] += 1
    return counts


def stream_delay_summary(ingress, egress, matched):
    delays_by_ssrc = defaultdict(list)
    for key in matched:
        before, after = ingress[key][0], egress[key][0]
        delays_by_ssrc[key[2]].append((after - before) * 1000)
    min_pairs = 20
    stream_p95 = [_percentiles(delays)["p95"] for delays in delays_by_ssrc.values() if len(delays) >= min_pairs]
    return {
        "matched_ssrcs": len(delays_by_ssrc),
        "evaluated_ssrcs": len(stream_p95),
        "minimum_pairs_per_ssrc": min_pairs,
        "distribution_of_ssrc_p95_ms": _percentiles(stream_p95),
        "ssrcs_with_p95_above_5ms": sum(p95 > 5 for p95 in stream_p95),
    }


def audit(path, shards, *, stream_delays=False, window=None, closed_ingress_ms=None, packet_owner=None, codec="PCMA"):
    paths = {}
    for index, shard in enumerate(shards):
        uac, uas = shard["uac_ip"], shard["uas_ip"]
        paths[(uac, SBC_IP)] = index, "forward", "ingress"
        paths[(SBC_IP, uas)] = index, "forward", "egress"
        paths[(uas, SBC_IP)] = index, "reverse", "ingress"
        paths[(SBC_IP, uac)] = index, "reverse", "egress"
    packets = {
        (side, index, direction): {} for index in range(len(shards))
        for direction in ("forward", "reverse") for side in ("ingress", "egress")
    }
    duplicates = Counter()
    ingress_tuples = defaultdict(dict)
    for at, data, linktype in _iter_pcap(path, strict_records=True):
        if window is not None and not window[0] - 0.25 <= at < window[1] + 0.25:
            continue
        udp = _ipv4_udp(data, linktype)
        if udp is None or udp[:2] not in paths:
            continue
        frame = rtp_frame(udp[4], codec)
        if frame is None:
            continue
        index, direction, side = paths[udp[:2]]
        table = packets[(side, index, direction)]
        key, payload = frame
        flow = (udp[0], udp[2], udp[1], udp[3])
        if packet_owner is not None:
            key = (*key, packet_owner(flow, at))
        if key in table:
            duplicates[(index, direction, side)] += 1
        else:
            table[key] = at, payload
            if side == "ingress" and closed_ingress_ms is not None:
                ingress_tuples[index, direction][key] = flow
    rows = []
    for index in range(len(shards)):
        for direction in ("forward", "reverse"):
            ingress = packets[("ingress", index, direction)]
            egress = packets[("egress", index, direction)]
            if window is not None:
                active_keys = {key for packets in (ingress, egress) for key, (at, _) in packets.items()
                               if window[0] <= at < window[1]}
                ingress = {key: ingress[key] for key in active_keys & ingress.keys()}
                egress = {key: egress[key] for key in active_keys & egress.keys()}
            matched = ingress.keys() & egress.keys()
            closed = {}
            if closed_ingress_ms is not None:
                for key in ingress.keys() - matched:
                    elapsed = closed_ingress_ms(ingress_tuples[index, direction][key], ingress[key][0])
                    if elapsed is not None:
                        closed[key] = elapsed
                ingress = {key: record for key, record in ingress.items() if key not in closed}
            row = {
                "shard": index, "direction": direction, "matched": len(matched),
                "payload_mismatches": sum(ingress[key][1] != egress[key][1] for key in matched),
                "time_inversions": sum(egress[key][0] < ingress[key][0] for key in matched),
                "ingress_only": len(ingress) - len(matched), "egress_only": len(egress) - len(matched),
                "ingress_only_positions": unmatched_positions(ingress, matched),
                "egress_only_positions": unmatched_positions(egress, matched),
                "duplicate_ingress_candidates": duplicates[(index, direction, "ingress")],
                "duplicate_egress_candidates": duplicates[(index, direction, "egress")],
            }
            if closed_ingress_ms is not None:
                row["after_confirmed_delete"] = len(closed)
                row["after_confirmed_delete_ms"] = _percentiles(list(closed.values()))
            if stream_delays:
                row["stream_delays"] = stream_delay_summary(ingress, egress, matched)
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--sample", required=True, type=int)
    parser.add_argument("--stream-delays", action="store_true",
                        help="resume a distribuição de atraso p95 entre SSRCs verificados")
    args = parser.parse_args()
    result = json.loads((args.run / "result.json").read_text())
    samples = result.get("rtp_samples", [])
    codec = CODEC_BY_MODE.get(result.get("mode"))
    if codec is None or not 1 <= args.sample <= len(samples):
        parser.error("informe uma amostra de Bridge ou pass-through")
    sample = samples[args.sample - 1]
    if sample.get("capture_log_dropped") != "0 packets dropped by kernel" or sample.get("packet_cap_hit"):
        parser.error("amostra RTP incompleta")
    metadata = sample["capture_file"]
    name = metadata["path"]
    if not name or Path(name).name != name:
        parser.error("arquivo de captura fora do diretório da rodada")
    path = args.run / name
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != metadata["sha256"] or path.stat().st_size != metadata["bytes"]:
        parser.error("SHA-256 ou tamanho do PCAP divergente")
    rows = audit(path, result["parameters"]["shards"], stream_delays=args.stream_delays,
                 codec=codec, window=sample.get("payload_window_epoch"))
    verified = bool(rows) and all(row["matched"] and not any(row[key] for key in (
        "payload_mismatches", "time_inversions", "duplicate_ingress_candidates", "duplicate_egress_candidates",
    )) for row in rows)
    print(json.dumps({"sample": args.sample, "sha256": digest, "matched_bytes_verified": verified, "rows": rows}, indent=2))
    return int(not verified)


if __name__ == "__main__":
    raise SystemExit(main())
