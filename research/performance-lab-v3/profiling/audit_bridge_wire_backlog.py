"""Pair captured RTP prefixes around a candidate Bridge wire-cadence episode."""

import argparse
from collections import defaultdict
import json
from pathlib import Path

from audit_bridge_aged_backlog import AGE_US, aged_episodes, episode_summary, shard_routes
from audit_bridge_wire_cadence import inputs, intersects, microseconds
from audit_guest_clock import inspect
from audit_g729_rtp_backlog import collect, digest, p99
from rtp_analysis import _ipv4_udp, _iter_pcap
from scenarios import SBC_IP


PAD_US = 150_000


def cut_inputs(run, offset, duration):
    control, result = inputs(run)
    origin = control["StartUS"]
    left, right = origin + offset, origin + offset + duration
    low, high = left - PAD_US, right + PAD_US
    if duration <= 0 or high - low > 2_000_000 or not origin <= low < high <= control["EndUS"]:
        raise ValueError("O recorte precisa caber na janela sustentada")
    return {**control, "StartUS": low, "EndUS": high}, result, origin, (left, right)


def audit(run, capture, offset, duration):
    control, result, origin, focus = cut_inputs(run, offset, duration)
    low, high = control["StartUS"], control["EndUS"]
    daemons = {row["ng_port"]: (row["port_min"], row["port_max"]) for row in result["p4"]["daemons"]}
    peers, pools, routes = {}, {}, {}
    for index, ng, caller, callee in shard_routes(result):
        peers[caller], peers[callee] = (index, 0), (index, 1)
        pools[index], routes[index] = daemons[ng], ng
    frames = 0
    raw_times = defaultdict(lambda: ([], []))
    left, right = focus
    for stamp, frame, link in _iter_pcap(capture, strict_records=True):
        at = microseconds(stamp)
        if link != 1 or len(frame) != 96 or not low <= at < high:
            raise ValueError("Cabeçalho fora do formato ou da janela extraída")
        frames += 1
        if left <= at < right:
            udp = _ipv4_udp(frame, link)
            if udp is None or len(udp[4]) != 54 or udp[4][1] & 127 != 8:
                raise ValueError("Recorte contém registro fora do perfil PCMA")
            source, dest, sport, dport, _, _ = udp
            if dest == SBC_IP and source in peers:
                shard, direction = peers[source]
                ingress, port = 0, dport
            elif source == SBC_IP and dest in peers:
                shard, inverse = peers[dest]
                direction, ingress, port = 1 - inverse, 1, sport
            else:
                raise ValueError("Registro RTP fora das pernas P4")
            if not pools[shard][0] <= port <= pools[shard][1]:
                raise ValueError("Cabeçalho RTP fora do pool do shard")
            key = f"{routes[shard]}/{('forward', 'reverse')[direction]}"
            raw_times[key][ingress].append(at)
    if not frames:
        raise ValueError("Recorte sem cabeçalhos")
    pairs, ambiguous, inversions = collect(capture, (low / 1e6, high / 1e6), peers, pools, payload_type=8)
    groups = defaultdict(list)
    for (shard, direction), rows in pairs.items():
        group = f"{routes[shard]}/{('forward', 'reverse')[direction]}"
        groups[group].extend((microseconds(entry[0]), microseconds(finish[0])) for entry, finish in rows)

    clock = inspect(run / "bridge", 0.25)
    intervals = [(microseconds(change["wall_before_epoch"]), microseconds(change["wall_after_epoch"]))
                 for change in clock["changes"]]
    combined = [pair for group in groups.values() for pair in group]
    if not combined:
        raise ValueError("Recorte sem pares RTP confirmados pelo prefixo")
    episodes = aged_episodes(combined)
    delays = [finish - entry for entry, finish in combined]
    midpoint = (left + right) // 2
    by_leg = {}
    for name, pairs in sorted(groups.items()):
        observed = [(entry, finish) for entry, finish in pairs if entry <= midpoint < finish]
        ingress, egress = raw_times[name]
        focus_pairs = [(entry, finish) for entry, finish in pairs if left <= entry < right]
        by_leg[name] = {
            "raw_ingress_in_focus": len(ingress),
            "raw_egress_in_focus": len(egress),
            "first_ingress_after_focus_start_us": min(ingress) - left if ingress else None,
            "last_ingress_after_focus_start_us": max(ingress) - left if ingress else None,
            "paired_packets_entering_during_focus": len(focus_pairs),
            "maximum_delay_of_focus_ingress_us": max((finish - entry for entry, finish in focus_pairs), default=None),
            "paired_packets_leaving_during_focus": sum(left <= finish < right for _, finish in pairs),
            "pending_at_focus_midpoint": len(observed),
            "pending_over_5ms_at_focus_midpoint": sum(midpoint - entry > AGE_US for entry, _ in observed),
            "pending_before_focus_with_egress_after_focus": sum(entry < left and finish >= right for entry, finish in pairs),
            "maximum_age_at_focus_midpoint_us": max((midpoint - entry for entry, _ in observed), default=0),
        }
    return {
        "status": "OFFLINE_PREFIX_DIAGNOSTIC",
        "capacity_eligible": False,
        "full_capture_sha256": control["SHA256"], "full_capture_records_verified_by_extractor": control["Records"],
        "extract_sha256": digest(capture),
        "result_sha256": clock["inputs_sha256"]["result.json"],
        "sampler_sha256": clock["inputs_sha256"]["sampler.jsonl"],
        "offset_us": offset, "duration_us": duration, "padding_each_edge_us": PAD_US,
        "focus_intersects_detected_clock_change": intersects(left, right, intervals),
        "pcma_records_in_extract": frames, "pairs": len(combined),
        "records_outside_unique_pairs": frames - 2 * len(combined),
        "ambiguous_keys_excluded": len(ambiguous), "inversions_excluded": inversions,
        "matched_p99_us": p99(delays),
        "matched_over_5ms": sum(delay > AGE_US for delay in delays),
        "longest_aged_episode": episode_summary(groups, episodes[0], origin, intervals) if episodes else None,
        "focus_by_ng_direction": by_leg,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("offset_us", type=int)
    parser.add_argument("duration_us", type=int)
    parser.add_argument("--extract", type=Path)
    args = parser.parse_args()
    if args.extract:
        report = audit(args.run, args.extract, args.offset_us, args.duration_us)
    else:
        report = cut_inputs(args.run, args.offset_us, args.duration_us)[0]
    print(json.dumps(report, indent=2))
