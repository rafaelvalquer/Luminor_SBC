"""Resume quando ocorreram os maiores hiatos direcionais do replay G.729."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
from pathlib import Path


def relative_ms(epoch, origin):
    return round((epoch - origin) * 1000, 3)


def summarize(intervals, origin):
    edges = defaultdict(int)
    for start, end in intervals:
        edges[start] += 1
        edges[end] -= 1
    groups = []
    active = 0
    for epoch, change in sorted(edges.items()):
        if active == 0 and change > 0:
            start = epoch
            peak = 0
        active += change
        peak = max(peak, active)
        if active == 0:
            groups.append({
                "interval_after_sustained_ms": [relative_ms(start, origin), relative_ms(epoch, origin)],
                "peak_overlapping_directions": peak,
            })
    return groups


def service_intervals(result):
    services = result.get("p4_full_services", {})
    boundaries = {
        name: (row.get("query_start_epoch"), row.get("query_end_epoch"))
        for name in ("cdr_at_window_start", "active_cdr") if (row := services.get(name))
    }
    console = services.get("console_start_epoch"), services.get("console_seen_by_epoch")
    if all(value is not None for value in console):
        boundaries["console_supervisor_envelope"] = console
    for name, (start, end) in boundaries.items():
        if start is None or end is None or not all(map(math.isfinite, (start, end))) or end < start:
            raise ValueError(f"Intervalo administrativo não verificável: {name}")
    return boundaries


def audit(previous_path, replay_path, reference_path, result_path):
    reference = json.loads(reference_path.read_bytes())
    previous_bytes = previous_path.read_bytes()
    replay_bytes = replay_path.read_bytes()
    result_bytes = result_path.read_bytes()
    result = json.loads(result_bytes)
    if (sha256(previous_bytes).hexdigest() != reference["replay_sha256"]
            or sha256(result_bytes).hexdigest() != reference["result_sha256"]):
        raise ValueError("O replay anterior ou o resultado diverge dos hashes publicados")

    previous = json.loads(previous_bytes)
    replay = json.loads(replay_bytes)
    media = replay["supplemental_media"]
    headers = media["headers"]
    origin, end = headers["window_epoch"]
    if (replay["result_sha256"] != reference["result_sha256"] or headers["codec"] != "G729"
            or (origin, end) != (result["window"]["start_epoch"], result["window"]["end_epoch"])):
        raise ValueError("O replay novo usa outro resultado, codec ou janela")

    intervals_by_shard = defaultdict(list)
    timed_ingress_overlap = defaultdict(int)
    for direction in headers["directions"]:
        gaps = direction.pop("max_gap_intervals_epoch", None)
        if (gaps is not None) != direction["long_media_gap"]:
            raise ValueError("Intervalo de hiato ausente ou incompatível com o gate")
        if gaps is None:
            continue
        for leg in ("ingress", "egress"):
            start, finish = gaps[leg]
            if (not all(map(math.isfinite, (start, finish))) or not start < finish
                    or not origin <= finish < end
                    or abs((finish - start) * 1000 - direction[f"{leg}_max_gap_ms"]) > 0.001):
                raise ValueError("Limites do hiato divergem da duração ou da janela auditada")
        incoming, outgoing = gaps["ingress"], gaps["egress"]
        if outgoing[1] - outgoing[0] <= 0.25 or incoming[1] - incoming[0] > 0.25:
            raise ValueError("A rodada de referência deve conter somente violações de egresso")
        port = direction["ng_port"]
        intervals_by_shard[port].append(outgoing)
        timed_ingress_overlap[port] += max(incoming[0], outgoing[0]) < min(incoming[1], outgoing[1])
    if replay != previous:
        raise ValueError("O replay modificou o laudo além dos intervalos de hiato")

    services = service_intervals(result)
    return {
        "scope": "G729 c1720/600 s, maiores hiatos do egresso nas direções reprovadas",
        "result_sha256": reference["result_sha256"],
        "previous_replay_sha256": reference["replay_sha256"],
        "annotated_replay_sha256": sha256(replay_bytes).hexdigest(),
        "recorder_sha256": media["recorder_sha256"],
        "records": headers["records"],
        "status": media["status"],
        "capacity_eligible": replay["capacity_eligible"],
        "observed_services_after_sustained_ms": {
            name: [relative_ms(start, origin), relative_ms(end, origin)]
            for name, (start, end) in services.items()
        },
        "by_ng_port": {
            port: {
                "directions": len(intervals),
                "directions_with_overlapping_maximum_ingress_gap": timed_ingress_overlap[port],
                "directions_with_maximum_egress_gap_overlapping_services": {
                    name: sum(lo <= end and hi >= start for lo, hi in intervals)
                    for name, (start, end) in services.items()
                },
                "egress_clusters": summarize(intervals, origin),
            }
            for port, intervals in sorted(intervals_by_shard.items())
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ("previous", "replay", "reference", "result"):
        parser.add_argument(argument, type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.previous, args.replay, args.reference, args.result), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
