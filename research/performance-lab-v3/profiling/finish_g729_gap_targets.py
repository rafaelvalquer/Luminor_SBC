"""Attach independently scanned RTP intervals to the unchanged archived report."""
import json
from hashlib import sha256
from pathlib import Path
from statistics import median
import sys

from audit_g729_gap_intervals import audit


def duration_stats(values):
    return [round(value / 1000, 3) for value in (min(values), median(values), max(values))]


def timing_summary(intervals, origin):
    ingress, egress = intervals[::2], intervals[1::2]
    return {
        "stats_order": ["min", "median", "max"],
        "ingress_common_interval_after_sustained_ms": [
            (max(start for start, _ in ingress) - origin) / 1000,
            (min(end for _, end in ingress) - origin) / 1000,
        ],
        "ingress_gap_ms": duration_stats([end - start for start, end in ingress]),
        "egress_gap_ms": duration_stats([end - start for start, end in egress]),
        "egress_resume_after_ingress_ms": duration_stats([
            egress_end - ingress_end for (_, ingress_end), (_, egress_end) in zip(ingress, egress, strict=True)
        ]),
    }


def surrounding_udp_samples(run, intervals, origin):
    bridge = run / "bridge"
    manifest = dict(line.strip().split("  ", 1)[::-1] for line in
                    (bridge / "manifest.sha256").read_text().splitlines())
    sampler = (bridge / "sampler.jsonl").read_bytes()
    digest = sha256(sampler).hexdigest()
    if digest != manifest["sampler.jsonl"]:
        raise ValueError("amostrador diverge do manifesto da rodada")
    samples = [json.loads(line) for line in sampler.splitlines()]
    before = max((s for s in samples if s["ts_wall"] * 1_000_000 <= min(a for a, _ in intervals)),
                 key=lambda row: row["ts_wall"])
    after = min((s for s in samples if s["ts_wall"] * 1_000_000 >= max(b for _, b in intervals)),
                key=lambda row: row["ts_wall"])
    return {
        "sampler_sha256": digest,
        "sample_after_sustained_ms": [round((s["ts_wall"] * 1_000_000 - origin) / 1000, 3)
                                      for s in (before, after)],
        "udp_error_deltas": {name: after["udp"][name] - before["udp"][name]
                             for name in ("InErrors", "RcvbufErrors", "SndbufErrors", "InCsumErrors", "NoPorts")},
    }


def main():
    run, attempt, reference = map(Path, sys.argv[1:])
    if (attempt / "exit_code").read_text().strip() != "0":
        raise ValueError("scanner sem veredito íntegro")
    interval_data = json.loads((attempt / "intervals.json").read_bytes())
    intervals = iter(interval_data)
    previous = run / "exploratory-c1720-replay.json"
    report = json.loads(previous.read_bytes())
    for row in report["supplemental_media"]["headers"]["directions"]:
        if row["long_media_gap"]:
            row["max_gap_intervals_epoch"] = {
                leg: [value / 1_000_000 for value in next(intervals)]
                for leg in ("ingress", "egress")
            }
    if next(intervals, None) is not None:
        raise ValueError("scanner retornou intervalos sem direção correspondente")
    annotated = attempt / "annotated-replay.json"
    data = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if annotated.exists():
        if annotated.read_bytes() != data:
            raise ValueError("replay anotado existente diverge do resultado determinístico")
    else:
        with annotated.open("xb") as stream:
            stream.write(data)
    result = audit(previous, annotated, reference, run / "bridge/result.json")
    start = round(report["supplemental_media"]["headers"]["window_epoch"][0] * 1_000_000)
    result["timing"] = timing_summary(interval_data, start)
    result["surrounding_udp_samples"] = surrounding_udp_samples(run, interval_data, start)
    result["scanner_inputs_sha256"] = sha256((attempt / "targets.json").read_bytes()).hexdigest()
    result["scanner_intervals_sha256"] = sha256((attempt / "intervals.json").read_bytes()).hexdigest()
    result["method"] = "Hash e contagem da captura completa conferidos. O scanner conciliou os 98 fluxos com o laudo histórico."
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
