"""Correlate RTP with the retained suffix of an overwritten Bridge scheduler trace."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

lab = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(lab / "network"), str(lab / "capacity")]
from audit_bridge_engine_sched import verify_roster
from audit_bridge_poller_wait_media import checked, collect, latency_stats
from audit_virtio_sched_trace import TaskTrace, checked_tasks, clock_window, read_events


class Timeline(TaskTrace):
    def __init__(self, window):
        super().__init__(window)
        self.long_ready = []

    def interval(self, metric, start, end):
        super().interval(metric, start, end)
        if metric == "runnable_wait" and self.window[0] <= start < end <= self.window[1] and end-start >= 5_000_000:
            self.long_ready.append((start, end))


def retained_window(events, counters, written, window, guard):
    loss = sum(row["overrun"] for row in counters.values())
    if written != len(events) + loss or not loss:
        raise ValueError("Contabilidade de eventos ftrace não confere")
    first, last = {}, {}
    for event in events:
        first.setdefault(event.cpu, event.at)
        last[event.cpu] = event.at
    affected = {}
    for name, row in counters.items():
        if row["dropped_events"] or row["commit_overrun"]:
            raise ValueError("Perda de trace fora do prefixo sobrescrito")
        if not row["overrun"]:
            continue
        cpu = int(name.removeprefix("cpu"))
        if (cpu not in first or first[cpu] >= window[0] - guard or last[cpu] <= window[1] + guard):
            raise ValueError(f"CPU {cpu} não cobre a janela RTP com margem")
        affected[name] = {"overwrite": row["overrun"],
                          "retained_lead_ns": window[0] - first[cpu], "retained_tail_ns": last[cpu] - window[1]}
    return max(first[int(name.removeprefix("cpu"))] for name in affected), affected


def link_to_media(run, result, sample):
    peers = {shard[role]: (shard["index"], direction) for shard in result["parameters"]["shards"]
             for direction, role in enumerate(("uac_ip", "uas_ip"))}
    p4 = result["p4"]
    daemons = {item["set_id"]: item for item in p4["daemons"]}
    by_shard = {index: daemons[p4["ingress_trunk_sets"][f"pbx_{index}"]] for index, _ in peers.values()}
    ports = {index: (item["port_min"], item["port_max"]) for index, item in by_shard.items()}
    pairs, ambiguous, inversions = collect(run / "rtp_sample.pcap", sample["payload_window_epoch"],
                                           peers, ports, payload_type=8)
    if ambiguous or inversions:
        raise ValueError("Pareamento RTP com ambiguidade ou inversão de relógio")
    by_ng = defaultdict(list)
    for (shard, direction), group in pairs.items():
        by_ng[by_shard[shard]["ng_port"], direction].extend(group)
    if len(by_ng) != 4:
        raise ValueError("A captura precisa cobrir dois relays e as duas direções")
    return by_ng



def classify_transit(pairs, windows, guard):
    """Split pairs by measurable time intersection with the same relay's waits."""
    groups = {"arrival_in_wait": [], "transit_overlaps_wait": [],
              "clock_boundary_only": [], "outside_long_wait": []}
    for entry, finish in pairs:
        start, end = entry[0], finish[0]
        if any(a + guard < start < b - guard for a, b in windows):
            label = "arrival_in_wait"
        elif any(start < b - guard and end > a + guard for a, b in windows):
            label = "transit_overlaps_wait"
        elif any(start < b + guard and end > a - guard for a, b in windows):
            label = "clock_boundary_only"
        else:
            label = "outside_long_wait"
        groups[label].append((entry, finish))
    return {name: latency_stats(values) for name, values in groups.items()}

def audit(run, expected):
    result_file = run / "result.json"
    meta_file = run / "bridge-sched-meta.json"
    trace_file = run / "bridge-sched-trace.txt"
    for file, key in ((result_file, "result_sha256"), (meta_file, "trace_meta_sha256"), (trace_file, "trace_sha256")):
        checked(file, expected[key])
    result = json.loads(result_file.read_bytes())
    meta = json.loads(meta_file.read_bytes())
    sample = result["rtp_samples"][0]
    if (result["mode"] != "bridge" or meta["clock"] != "mono" or not meta["sampling"]["complete"]
            or sample["capture_file"]["path"] != "rtp_sample.pcap" or sample["packet_cap_hit"]
            or sample["capture_log_dropped"] != "0 packets dropped by kernel"):
        raise ValueError("Controle incompatível com o primeiro recorte")
    checked(run / "rtp_sample.pcap", sample["capture_file"]["sha256"])
    verify_roster(meta)
    tasks = checked_tasks(meta["tasks"])
    start, end = sample["payload_window_epoch"]
    _, window, uncertainty = clock_window(meta["anchors"], {"host_window_start": start, "host_window_end": end},
                                           meta["sampling"]["tracing_on_ns"], meta["tracing_end_ns"])
    anchors = meta["anchors"]
    centers = [(row["mono_start_ns"] + row["mono_end_ns"]) // 2 for row in anchors]
    guard = max(max(uncertainty),
                (max(row["mono_end_ns"] - row["mono_start_ns"] for row in anchors) + 1) // 2
                + max(b-a for a, b in zip(centers, centers[1:])) // 1000 + 101_000)

    def realtime(mono):
        upper = min(bisect_right(centers, mono), len(anchors) - 1)
        wall = anchors[upper - 1]["wall_ns"]
        span = anchors[upper]["wall_ns"] - wall
        return (wall + (mono - centers[upper - 1]) * span // (centers[upper] - centers[upper - 1])) / 1e9

    with trace_file.open(encoding="utf-8") as source:
        header = "".join(next(source) for _ in range(3))
        retained, written = map(int, re.search(r"entries-in-buffer/entries-written: (\d+)/(\d+)", header).groups())
        events = read_events(source, tasks, {int(key.removeprefix("cpu")) for key in meta["overruns"]},
                             meta["tracing_start_ns"], meta["tracing_end_ns"])
    if len(events) != retained:
        raise ValueError("A listagem não contém todos os eventos retidos")
    cutoff, affected = retained_window(events, meta["overruns"], written, window, guard)
    timelines = {tid: Timeline(window) for tid, row in tasks.items()
                 if row["role"] == "rtpengine" and row["comm"] == "poller"}
    for event in events:
        if event.at < cutoff:
            continue
        if event.out in timelines:
            timelines[event.out].switch_out(event.at, event.cpu, event.state)
        if event.next in timelines:
            timelines[event.next].switch_in(event.at, event.cpu)
        if event.wake in timelines:
            timelines[event.wake].wake(event.at)

    by_ng = link_to_media(run, result, sample)
    waits = []
    windows_by_ng = defaultdict(list)
    guard_s = guard / 1e9
    for tid, timeline in timelines.items():
        ng = meta["relay_ports"][str(tasks[tid]["process_pid"])]
        for low, high in timeline.long_ready:
            a, b = realtime(low), realtime(high)
            windows_by_ng[ng].append((a, b))
            media = {}
            for direction, label in enumerate(("forward", "reverse")):
                waiting = [(i, o) for i, o in by_ng[ng, direction] if a + guard_s < i[0] < b - guard_s]
                media[label] = {
                    **latency_stats(waiting),
                    "forwarded_before_dispatch_with_guard": sum(o[0] < b - guard_s for _, o in waiting),
                }
            waits.append({"ng_port": ng, "start_ms_from_sample": round((a-start)*1000, 3),
                          "ready_wait_ms": (high-low)/1e6, "arrivals_during_wait": media})
    return {
        "scope": "first_bridge_recut_retained_suffix_only",
        "trace_full_classification": expected["trace_status"],
        "capacity_eligible": False,
        "overwrite_observed": written - retained,
        "boundary_guard_ns": guard,
        "affected_cpus": affected,
        "rtp_sample_sha256": sample["capture_file"]["sha256"],
        "rtp_pairs": sum(map(len, by_ng.values())),
        "transit_relative_to_same_relay_waits": {
            f"{ng}/{('forward', 'reverse')[direction]}": classify_transit(pairs, windows_by_ng[ng], guard_s)
            for (ng, direction), pairs in sorted(by_ng.items())
        },
        "waits": sorted(waits, key=lambda row: row["start_ms_from_sample"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge_directory", type=Path)
    parser.add_argument("archived_trace_summary", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.bridge_directory, json.loads(args.archived_trace_summary.read_bytes())), indent=2))


if __name__ == "__main__":
    main()
