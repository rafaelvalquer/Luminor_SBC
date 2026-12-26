#!/usr/bin/env python3
"""Mede intervalos de ingresso PCMA por endereço e porta locais em PCAP."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "regression-tests"),
                str(HERE.parents[2] / "benchmarks/capacity-cps10/generator")]
from audit_pcma_payload import rtp_frame
from experiment import SBC_IP
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles


LIMITS_US = (100, 1000, 5000, 10000, 20000)


def summarize(gaps):
    gaps.sort()
    return {"intervals": len(gaps), "gap_us": _percentiles(gaps),
            "at_most_us": {limit: bisect_right(gaps, limit) for limit in LIMITS_US}}


def audit(pcap, report, caller_ips, callee_ips):
    window = report["window"]
    start, end = window["start_epoch"], window["end_epoch"]
    if report["status"] != "PASS" or not start < end:
        raise ValueError("auditoria Bridge incompleta")
    sources = {ip: "uac_to_sbc" for ip in caller_ips}
    sources.update({ip: "uas_to_sbc" for ip in callee_ips})
    direction_counts = dict.fromkeys(sources.values(), 0)
    arrivals = defaultdict(list)
    capture_count = 0
    for at, raw, linktype in _iter_pcap(pcap, strict_records=True):
        capture_count += 1
        if not start <= at <= end:
            continue
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            raise ValueError("registro do Bridge sem UDP IPv4")
        src, dst, sport, dport, payload, _ = packet
        if dst != SBC_IP or src not in sources:
            continue
        frame = rtp_frame(payload)
        if frame is None:
            continue
        (seq, timestamp, ssrc), _ = frame
        direction_counts[sources[src]] += 1
        arrivals[dst, dport].append((round(at * 1_000_000), src, sport, ssrc, seq, timestamp))
    expected = {direction: report["rtp"]["directions"][direction]["packets"]
                for direction in ("uac_to_sbc", "uas_to_sbc")}
    if capture_count != report["capture_packets_each_side"] or direction_counts != expected or not arrivals:
        raise ValueError("inventário de ingresso diverge da auditoria Bridge")
    short_gaps = Counter()
    per_socket = []
    for values in arrivals.values():
        values.sort(key=lambda item: item[0])
        for before, after in zip(values, values[1:]):
            gap = after[0] - before[0]
            per_socket.append(gap)
            if gap > 1000:
                continue
            if before[1:4] != after[1:4]:
                short_gaps["other_rtp_source"] += 1
            elif ((after[4] - before[4]) % (1 << 16), (after[5] - before[5]) % (1 << 32)) == (1, 160):
                short_gaps["adjacent_pcma_frames"] += 1
            else:
                short_gaps["other_sequence_or_timestamp"] += 1
    combined = sorted(item[0] for values in arrivals.values() for item in values)
    return {"window_seconds": end - start, "capture_records": capture_count,
            "ingress_pcma": direction_counts, "local_tuples": len(arrivals),
            "same_socket": summarize(per_socket),
            "same_socket_under_or_equal_1ms": dict(short_gaps),
            "all_ingress_tuples": summarize([b - a for a, b in zip(combined, combined[1:])])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path, help="arquivo Bridge extraído e verificado")
    args = parser.parse_args()
    report = json.loads((args.trial / "audit.json").read_text(encoding="utf-8"))
    bridge = json.loads((args.trial / "bridge/result.json").read_text(encoding="utf-8"))
    shards = bridge["parameters"]["shards"]
    result = audit(args.trial / "sbc.pcap", report, {s["uac_ip"] for s in shards}, {s["uas_ip"] for s in shards})
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
