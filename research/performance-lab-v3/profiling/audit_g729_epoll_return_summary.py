"""Vincula o histograma epoll aos quatro relays e ao manifesto da execução."""

import argparse
from hashlib import sha256
import json
from pathlib import Path


def read_bound(bridge, manifest, name):
    data = (bridge / name).read_bytes()
    fingerprint = sha256(data).hexdigest()
    entries = [line for line in manifest if line.endswith(f"  {name}")]
    if entries != [f"{fingerprint}  {name}"]:
        raise ValueError(f"Hash de {name} fora do manifesto")
    return json.loads(data), fingerprint


def audit(bridge):
    manifest = (bridge / "manifest.sha256").read_text().splitlines()
    result, result_hash = read_bound(bridge, manifest, "result.json")
    trace, trace_hash = read_bound(bridge, manifest, "bridge-sched-meta.json")
    histogram, hist_hash = read_bound(bridge, manifest, "bridge-epoll-histogram.json")
    declared = trace["epoll_return_histogram"]
    params = result["parameters"]
    if (
        result.get("native_epoll_histogram_requested") is not True
        or result.get("native_sockdiag_requested") is True
        or result.get("capacity_eligible") is not False
        or result.get("sched_diagnostic_profile") != "g729-c2000-api6"
        or result.get("bridge_sched_rtp_sample") != 1
        or (params["target_calls"], params["window_s"], params["caps"], params["shard_count"]) != (2000, 300, 10, 4)
        or histogram["schema"] != "luminor-tracefs-epoll-return-v1"
        or histogram["capacity_eligible"] or histogram["status"] != "DIAGNOSTIC"
        or declared != {"file": "bridge-epoll-histogram.json", "status": "DIAGNOSTIC", "capacity_eligible": False}
    ):
        raise ValueError("Histograma epoll inelegível ou de outro perfil")

    expected = dict(zip(range(22250, 22254), (16, 18, 20, 22), strict=True))
    rows = sorted(histogram["pollers"], key=lambda row: row["ng_port"])
    if len(rows) != len(expected) or {row["ng_port"]: row["cpu"] for row in rows} != expected:
        raise ValueError("O histograma não cobre os quatro pollers nas CPUs esperadas")
    summary = []
    for row in rows:
        counts = {int(value): hits for value, hits in row["returns"].items()}
        positives = sum(hits for value, hits in counts.items() if value > 0)
        above = sum(hits for value, hits in counts.items() if value > 16)
        maximum = max(counts)
        if (not positives or positives != row["positive"] or above != row["above_16"]
                or maximum != row["max_positive"]):
            raise ValueError("Contadores epoll divergentes do histograma")
        summary.append({
            "ng_port": row["ng_port"], "cpu": row["cpu"], "positive_returns": positives,
            "above_16": above, "above_16_pct": round(100 * above / positives, 6),
            "max_ready_fds": maximum, "zero_returns": row["zero"], "error_returns": row["error"],
        })
    events = histogram["events"]
    if not events or any(row["totals"]["Dropped"] for row in events.values()):
        raise ValueError("A contagem epoll apresenta perda ou ausência de tracepoints")
    if sum(row["totals"]["Hits"] for row in events.values()) != sum(
        row["positive_returns"] + row["zero_returns"] + row["error_returns"] for row in summary
    ):
        raise ValueError("Os totais dos tracepoints divergem dos quatro pollers")
    positives = sum(row["positive_returns"] for row in summary)
    above = sum(row["above_16"] for row in summary)
    return {
        "scope": "g729_c2000_epoll_ready_fd_histogram",
        "capacity_eligible": False,
        "histogram_status": histogram["status"],
        "raw_classification": result["classification"],
        "raw_result_sha256": result_hash,
        "histogram_sha256": hist_hash,
        "trace_metadata_sha256": trace_hash,
        "tracepoints": {name: row["totals"] for name, row in events.items()},
        "positive_returns": positives,
        "above_16": above,
        "above_16_pct": round(100 * above / positives, 6),
        "pollers": summary,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.bridge), indent=2, ensure_ascii=False))
