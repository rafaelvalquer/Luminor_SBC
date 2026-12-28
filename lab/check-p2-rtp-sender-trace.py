#!/usr/bin/env python3
"""Correlate the stock RTPengine scheduling and forward journal with an RTP PCAP."""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from runpy import run_path


LAB = Path(__file__).resolve().parent
ORDER = run_path(str(LAB / "check-p2-rtp-order.py"))
SCHEDULE = re.compile(
    r"\bport (\d+)\]: .*Scheduling to send RTP packet \(seq (\d+) TS (\d+)\) in (-?\d+\.\d+) ms \(at (\d+\.\d+)\)"
)
FORWARD = re.compile(
    r"Forward to sink endpoint: local (\d+\.\d+\.\d+\.\d+:\d+) -> remote (\d+\.\d+\.\d+\.\d+:\d+)"
    r".*?\(RTP seq (\d+) TS (\d+) SSRC ([0-9a-fA-F]+)\)"
)


def journal_events(events):
    schedule = defaultdict(list)
    forward = defaultdict(list)
    for index, event in enumerate(events, 1):
        message = event["MESSAGE"]
        daemon_time, _, _ = message.partition("] ")
        provenance = {"log_order": index, "daemon_time": daemon_time.removeprefix("["),
                      "journal_monotonic_us": event.get("__MONOTONIC_TIMESTAMP"),
                      "journal_pid": event.get("_PID"), "journal_stream": event.get("_STREAM_ID")}
        match = SCHEDULE.search(message)
        if match:
            port, seq, timestamp, delay, target = match.groups()
            schedule[port, int(seq), int(timestamp) % (1 << 32)].append({
                **provenance, "delay_ms": float(delay), "deadline": target,
            })
        match = FORWARD.search(message)
        if match:
            local, remote, seq, timestamp, ssrc = match.groups()
            forward[local, remote, int(seq), int(timestamp), int(ssrc, 16)].append(provenance)
    return schedule, forward


def correlate(capture_rows, events):
    schedule, forward = journal_events(events)
    streams = defaultdict(list)
    ingress_ports = defaultdict(set)
    for line in capture_rows.splitlines():
        frame, _, src, sport, dst, dport, seq, timestamp, ssrc, _ = line.split("\t")
        if src == ORDER["RELAY"]:
            local, remote = f"{src}:{sport}", f"{dst}:{dport}"
            streams[local, remote].append((int(frame), int(seq), int(timestamp), int(ssrc, 16)))
        else:
            ingress_ports[int(ssrc, 16)].add(dport)

    summary = {}
    for (local, remote), packets in streams.items():
        matched = []
        missing = []
        ambiguous = []
        ambiguous_schedule = []
        missing_schedule = []
        scheduling = []
        forward_events = []
        wire_keys = Counter((seq, timestamp, ssrc) for _, seq, timestamp, ssrc in packets)
        for frame, seq, timestamp, ssrc in packets:
            candidates = forward[local, remote, seq, timestamp, ssrc]
            unique = wire_keys[seq, timestamp, ssrc] == 1
            if len(candidates) == 1 and unique:
                matched.append((frame, seq, candidates[0]["log_order"]))
                forward_events.append({"frame": frame, "seq": seq, **candidates[0]})
            else:
                (ambiguous if candidates else missing).append(frame)
            ports = ingress_ports[ssrc]
            plans = [plan for port in ports for plan in schedule[port, seq, timestamp]]
            if not plans:
                missing_schedule.append(frame)
            elif len(plans) != 1 or len(ports) != 1 or not unique:
                ambiguous_schedule.append(frame)
            else:
                scheduling.append({"frame": frame, "seq": seq, "ingress_port": next(iter(ports)), **plans[0]})
        summary[f"{local}->{remote}"] = {
            "wire_packets": len(packets),
            "matched_forward": len(matched),
            "missing_forward_frames": missing,
            "ambiguous_forward_frames": ambiguous,
            "forward_vs_wire_order": [
                [first, second] for first, second in zip(matched, matched[1:]) if first[2] >= second[2]
            ],
            "schedule_joined": len(scheduling),
            "ambiguous_schedule_frames": ambiguous_schedule,
            "missing_schedule_frames": missing_schedule,
            "schedule_min_delay_ms": min((event["delay_ms"] for event in scheduling), default=None),
            "schedule_max_delay_ms": max((event["delay_ms"] for event in scheduling), default=None),
            "schedule_events": scheduling,
            "forward_events": forward_events,
        }
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    with args.journal.open(encoding="utf-8") as source:
        report = correlate(ORDER["read_capture"](args.capture, 1), map(json.loads, source))
    if len(report) != 2:
        parser.error(f"expected two egress streams, found {len(report)}")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
