"""Diagnóstico offline da cauda RTP em rodadas P4 de transcoding."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

FRAME_MS = 20
TAIL_MS = 40


def summarize_tail(sessions, streams, stable, window):
    """Conta a cauda por diálogo e por intervalo de ingresso em uma janela útil."""
    report = {}
    arrivals, departures = defaultdict(list), defaultdict(list)
    for direction in ("forward", "reverse"):
        bins = defaultdict(Counter)
        packets_by_dialogue, late_dialogues, late_shards = Counter(), Counter(), Counter()
        previous_gap_late = compressed_late = 0
        for (index, sense), observations in streams.items():
            if sense != direction or index not in stable:
                continue
            caller = sessions[index]["caller"][0]
            previous = None
            for _, _, _, arrival, sent in observations:
                if window[0] <= arrival < window[1] and window[0] <= sent < window[1]:
                    bucket = int((arrival - window[0]) * 1000 // FRAME_MS)
                    row = bins[bucket]
                    row["packets"] += 1
                    packets_by_dialogue[index] += 1
                    arrivals[direction].append(arrival)
                    departures[direction].append(sent)
                    if (sent - arrival) * 1000 >= TAIL_MS:
                        row["late"] += 1
                        late_dialogues[index] += 1
                        late_shards[caller] += 1
                        if previous is not None:
                            previous_gap_late += (arrival - previous[0]) * 1000 >= 2 * FRAME_MS
                            compressed_late += (sent - previous[1]) * 1000 < FRAME_MS / 2
                previous = arrival, sent
        ingress = sum(row["packets"] for row in bins.values())
        if not ingress:
            raise ValueError("janela útil sem pares RTP estáveis elegíveis para diagnóstico")
        late = late_dialogues.total()
        by_ingress = sorted(bins.items(), key=lambda item: (item[1]["packets"], item[0]))
        quartile_size = len(by_ingress) // 4
        quartiles = {}
        if quartile_size:
            for name, group in (("lowest", by_ingress[:quartile_size]), ("highest", by_ingress[-quartile_size:])):
                quartiles[name] = {
                    "packets": sum(row["packets"] for _, row in group),
                    "late": sum(row["late"] for _, row in group),
                }
        report[direction] = {
            "packets": ingress,
            "late_packets": late,
            "stable_dialogues": len(stable),
            "late_dialogues": len(late_dialogues),
            "dialogues_with_at_least_90_pct_late": sum(
                count * 10 >= packets_by_dialogue[index] * 9 for index, count in late_dialogues.items()
            ),
            "largest_dialogue_late_packets": max(late_dialogues.values(), default=0),
            "late_packets_by_shard": sorted(late_shards.values(), reverse=True),
            "late_packets_after_ingress_gap_ge_40_ms": previous_gap_late,
            "late_packets_after_egress_gap_lt_10_ms": compressed_late,
            "ingress_quartiles": quartiles,
            "busiest_late_bins": [
                {"offset_ms": slot * FRAME_MS, "packets": row["packets"], "late": row["late"]}
                for slot, row in sorted(bins.items(), key=lambda item: (-item[1]["late"], item[0]))[:5]
                if row["late"]
            ],
        }
    report["egress_gaps"] = {
        "both": largest_gap(arrivals["forward"] + arrivals["reverse"],
                            departures["forward"] + departures["reverse"]),
        "forward": largest_gap(arrivals["forward"], departures["forward"], departures["reverse"]),
        "reverse": largest_gap(arrivals["reverse"], departures["reverse"], departures["forward"]),
    }
    return report


def largest_gap(arrivals, departures, other_departures=()):
    arrivals = sorted(arrivals)
    departures = sorted(departures)
    other_departures = sorted(other_departures)
    if len(departures) < 2:
        return None
    start, end = max(zip(departures, departures[1:]), key=lambda pair: pair[1] - pair[0])
    middle = (start + end) / 2
    return {
        "gap_ms": round((end - start) * 1000, 3),
        "ingress_in_gap": bisect_left(arrivals, end) - bisect_right(arrivals, start),
        "pending_at_midpoint": bisect_right(arrivals, middle) - bisect_right(departures, middle),
        "other_direction_egress_in_gap": (
            bisect_left(other_departures, end) - bisect_right(other_departures, start)
        ),
    }
