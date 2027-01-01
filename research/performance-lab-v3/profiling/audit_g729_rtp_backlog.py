#!/usr/bin/env python3
"""Measure matched RTP in flight inside existing lab recuts."""
import argparse
from collections import Counter, defaultdict
from hashlib import file_digest
import json
from math import ceil
from pathlib import Path
from struct import unpack_from

from rtp_analysis import _ipv4_udp, _iter_pcap
from scenarios import SBC_IP


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def p99(values):
    return sorted(values)[ceil(len(values) * 0.99) - 1]


def match_summary(pairs, start, elapsed):
    if not pairs:
        raise ValueError("Nenhum RTP vinculado por shard, direção, identidade e payload")
    delays = [(finish[0] - entry[0]) * 1000 for entry, finish in pairs]
    arrivals = Counter(int((entry[0] - start) * 1000) for entry, _ in pairs)
    events = sorted((stamp, frame, step) for pair in pairs
                    for (stamp, frame), step in zip(pair, (1, -1), strict=True))
    pending = maximum = peak_frame = 0
    peak_time = start
    for stamp, frame, step in events:
        pending += step
        if pending > maximum:
            maximum, peak_time, peak_frame = pending, stamp, frame
    if pending:
        raise ValueError("Contagem de pares não fecha")
    full_bins = [arrivals[ms] for ms in range(1, int(elapsed * 1000))]
    if not full_bins:
        raise ValueError("Janela insuficiente para contagem por milissegundo")
    return {
        "matched": len(pairs), "delay_p99_ms": round(p99(delays), 3),
        "delay_above_5ms": sum(value > 5 for value in delays),
        "ingress_p99_per_ms": p99(full_bins), "ingress_peak_per_ms": max(full_bins),
        "peak_pending_matches": maximum, "peak_pending_after_window_ms": round((peak_time - start) * 1000, 3),
        "peak_pending_frame": peak_frame,
    }


def peak_age_by_group(groups, peak_frame):
    peak, = (entry for flow in groups.values() for entry, _ in flow if entry[1] == peak_frame)
    recent_start = peak[0] - 0.005
    result = {}
    for group, flow in groups.items():
        ages_ms = []
        recent_ingress = recent_egress = 0
        for entry, finish in flow:
            recent_ingress += recent_start < entry[0] and entry <= peak
            recent_egress += recent_start < finish[0] and finish <= peak
            if entry <= peak < finish:
                ages_ms.append(round((peak[0] - entry[0]) * 1000, 6))
        result[group] = {
            "pending": len(ages_ms),
            "pending_older_than_5ms": sum(age > 5 for age in ages_ms),
            "max_pending_age_ms": round(max(ages_ms, default=0), 3),
            "matched_ingress_last_5ms": recent_ingress,
            "matched_egress_last_5ms": recent_egress,
        }
    return result


def collect(capture, window, peers, daemons, payload_type=18):
    ingress, egress = {}, {}
    repeated = set()
    for frame, (stamp, packet, framing) in enumerate(_iter_pcap(capture, strict_records=True), 1):
        if not window[0] <= stamp <= window[1]:
            continue
        segment = _ipv4_udp(packet, framing)
        if segment is None:
            continue
        source, dest, sport, dport, rtp, _ = segment
        if len(rtp) < 12 or rtp[0] >> 6 != 2 or rtp[1] & 127 != payload_type:
            continue
        if dest == SBC_IP and source in peers:
            index, direction = peers[source]
            relay_port, records = dport, ingress
        elif source == SBC_IP and dest in peers:
            index, inverse = peers[dest]
            direction, relay_port, records = 1 - inverse, sport, egress
        else:
            continue
        low, high = daemons[index]
        if not low <= relay_port <= high:
            raise ValueError("RTP fora do pool do shard")
        seq, timestamp, ssrc = unpack_from("!HII", rtp, 2)
        key = (index, direction, ssrc, seq, timestamp, rtp[12:])
        if key in records:
            repeated.add(key)
        else:
            records[key] = (stamp, frame)
    pairs = defaultdict(list)
    inversions = 0
    for key in (ingress.keys() & egress.keys()) - repeated:
        entry, finish = ingress[key], egress[key]
        if finish < entry:
            inversions += 1
        else:
            pairs[key[:2]].append((entry, finish))
    return pairs, repeated, inversions


def audit(run):
    bridge = run / "bridge"
    manifest = dict(reversed(line.split("  ", 1)) for line in
                    (bridge / "manifest.sha256").read_text().splitlines())
    result_path = bridge / "result.json"
    result_hash = digest(result_path)
    if manifest["result.json"] != result_hash:
        raise ValueError("Resultado fora do manifesto")
    result = json.loads(result_path.read_bytes())
    mode = result["mode"]
    payload_type = {"passthrough_g729": 18, "bridge": 8}.get(mode)
    if payload_type is None:
        raise ValueError("A coleta espera G.729 PT 18 ou Bridge PCMA PT 8")
    peers = {shard[role]: (shard["index"], direction) for shard in result["parameters"]["shards"]
             for direction, role in enumerate(("uac_ip", "uas_ip"))}
    p4 = result["p4"]
    by_set = {row["set_id"]: (row["port_min"], row["port_max"]) for row in p4["daemons"]}
    shard_sets = {index: p4["ingress_trunk_sets"][f"pbx_{index}"] for index, _ in peers.values()}
    daemons = {index: by_set[set_id] for index, set_id in shard_sets.items()}
    ng_by_set = {row["set_id"]: row["ng_port"] for row in p4["daemons"]} if mode == "bridge" else {}
    surveys = []
    for sample in result["rtp_samples"]:
        item = sample["capture_file"]
        name = item["path"]
        if Path(name).name != name:
            raise ValueError("Nome de recorte fora do diretório da rodada")
        capture = bridge / name
        fingerprint = digest(capture)
        if (fingerprint != item["sha256"] or fingerprint != manifest[name]
                or sample["packet_cap_hit"] or sample["capture_log_dropped"] != "0 packets dropped by kernel"):
            raise ValueError("Recorte fora do manifesto ou sem integridade de captura")
        window = sample["payload_window_epoch"]
        pairs, invalid, inversions = collect(capture, window, peers, daemons, payload_type)
        start, stop = window
        combined = [pair for flow in pairs.values() for pair in flow]
        survey = {
            "capture": name, "pcap_sha256": fingerprint,
            "start_after_sustained_ms": round((start - result["window"]["start_epoch"]) * 1000, 3),
            "ambiguous_keys_excluded": len(invalid), "inversions_excluded": inversions,
            "all": match_summary(combined, start, stop - start),
            "by_shard_direction": {f"{shard}/{('forward', 'reverse')[direction]}":
                                   match_summary(flow, start, stop - start)
                                   for (shard, direction), flow in sorted(pairs.items())},
        }
        if mode == "bridge":
            by_ng_direction = defaultdict(list)
            for (shard, direction), flow in pairs.items():
                by_ng_direction[(ng_by_set[shard_sets[shard]], direction)].extend(flow)
            groups = {
                f"{ng}/{('forward', 'reverse')[direction]}": flow
                for (ng, direction), flow in sorted(by_ng_direction.items())
            }
            survey["by_ng_direction"] = {
                group: match_summary(flow, start, stop - start) for group, flow in groups.items()
            }
            peak_age = peak_age_by_group(groups, survey["all"]["peak_pending_frame"])
            if sum(group["pending"] for group in peak_age.values()) != survey["all"]["peak_pending_matches"]:
                raise ValueError("A contagem no pico diverge do pareamento RTP")
            survey["global_peak_by_ng_direction"] = peak_age
        surveys.append(survey)
    return {"scope": "matched_rtp_in_flight_in_existing_recuts", "result_sha256": result_hash, "samples": surveys}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.run), indent=2, ensure_ascii=False))
