#!/usr/bin/env python3
"""Compare ingress and egress order for one PCMU/G.729 crossed-PRACK call."""

import argparse
from collections import Counter
import json
import math
import subprocess


RELAY = "192.168.56.20"
CALLER = ("192.168.56.10", "21000")
CALLEE = ("192.168.56.31", "22000")
FLOWS = {
    0x417000: ("pcmu-to-g729", CALLER, CALLEE, 0, 18),
    0x417001: ("g729-to-pcmu", CALLEE, CALLER, 18, 0),
}
WINDOWS = {"before": 100, "pending": 112, "settled": 124}


def read_capture(path, first_frame, last_frame=None):
    endpoint_pairs = " || ".join(
        f"(ip.addr == {address} && udp.port == {port})" for address, port in (CALLER, CALLEE)
    )
    display = f"rtp && frame.number >= {first_frame} && ip.addr == {RELAY} && ({endpoint_pairs})"
    if last_frame is not None:
        display += f" && frame.number <= {last_frame}"
    fields = ("frame.number", "frame.time_relative", "ip.src", "udp.srcport", "ip.dst", "udp.dstport",
              "rtp.seq", "rtp.timestamp", "rtp.ssrc", "rtp.p_type")
    command = ["tshark", "-n", "-r", str(path), "-d", "udp.port==21000,rtp",
               "-d", "udp.port==22000,rtp", "-Y", display, "-T", "fields"]
    for field in fields:
        command.extend(("-e", field))
    return subprocess.check_output(command, text=True)


def compare_legs(ingress, egress, expected):
    incoming = Counter(packet["seq"] for packet in ingress)
    outgoing = Counter(packet["seq"] for packet in egress)
    preceding = {packet["seq"]: packet for packet in ingress if incoming[packet["seq"]] == 1}
    paired = [(preceding[packet["seq"]], packet) for packet in egress
              if packet["seq"] in preceding and outgoing[packet["seq"]] == 1]
    delays = sorted((target["time"] - source["time"]) * 1000 for source, target in paired)
    spacing = [(second["time"] - first["time"]) * 1000 for first, second in zip(ingress, ingress[1:])]
    offsets = sorted({(target["timestamp"] - source["timestamp"]) % (1 << 32) for source, target in paired})
    reversals = [(first, second) for first, second in zip(egress, egress[1:]) if first["seq"] > second["seq"]]
    relay_reversals = [
        (first, second) for first, second in reversals
        if first["seq"] in preceding and second["seq"] in preceding
        and preceding[first["seq"]]["frame"] > preceding[second["seq"]]["frame"]
    ]
    return {
        "ingress_packets": len(ingress), "egress_packets": len(egress),
        "missing_ingress": sorted(set(expected) - incoming.keys()),
        "missing_egress": sorted(incoming.keys() - outgoing.keys()),
        "extra_egress": sorted(outgoing.keys() - incoming.keys()),
        "ingress_duplicates": sum(count - 1 for count in incoming.values()),
        "egress_duplicates": sum(count - 1 for count in outgoing.values()),
        "ingress_inversions": sum(first["seq"] > second["seq"] for first, second in zip(ingress, ingress[1:])),
        "egress_inversions": [[first["seq"], second["seq"], first["frame"], second["frame"]]
                              for first, second in reversals],
        "relay_inversions": [[first["seq"], second["seq"], first["frame"], second["frame"]]
                             for first, second in relay_reversals],
        "out_of_window_ingress": sorted(incoming.keys() - set(expected)),
        "out_of_window_egress": sorted(outgoing.keys() - set(expected)),
        "timestamp_offsets": offsets,
        "ingress_gap_ms": [round(min(spacing), 3), round(max(spacing), 3)] if spacing else [],
        "transit_p95_ms": round(delays[math.ceil(.95 * len(delays)) - 1], 3) if delays else None,
        "transit_max_ms": round(max(delays), 3) if delays else None,
    }


def analyze(records):
    streams = {name: ([], []) for name, *_ in FLOWS.values()}
    for line in records.splitlines():
        frame, time, src, sport, dst, dport, seq, timestamp, ssrc, payload = line.split("\t")
        if int(ssrc, 16) not in FLOWS:
            raise ValueError(f"unexpected SSRC {ssrc} at frame {frame}")
        name, source, target, in_type, out_type = FLOWS[int(ssrc, 16)]
        packet = {"frame": int(frame), "time": float(time), "seq": int(seq), "timestamp": int(timestamp)}
        if (src, sport, dst, int(payload)) == (*source, RELAY, in_type):
            streams[name][0].append(packet)
        elif (src, dst, dport, int(payload)) == (RELAY, *target, out_type):
            streams[name][1].append(packet)
        else:
            raise ValueError(f"unexpected endpoint or payload for {name} at frame {frame}")
    result = {}
    for name, (ingress, egress) in streams.items():
        windows = {}
        for window, start in WINDOWS.items():
            sequences = range(start, start + 12)
            windows[window] = compare_legs(
                [packet for packet in ingress if packet["seq"] in sequences],
                [packet for packet in egress if packet["seq"] in sequences],
                sequences,
            )
        result[name] = {**windows, "whole_call": compare_legs(ingress, egress, range(100, 136))}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap")
    parser.add_argument("--first-frame", type=int, default=1)
    parser.add_argument("--last-frame", type=int)
    args = parser.parse_args()
    if args.first_frame < 1 or (args.last_frame is not None and args.last_frame < args.first_frame):
        parser.error("capture frame interval is invalid")
    print(json.dumps(analyze(read_capture(args.pcap, args.first_frame, args.last_frame)), indent=2))


if __name__ == "__main__":
    main()
