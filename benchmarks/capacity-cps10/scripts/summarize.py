#!/usr/bin/env python3
"""Consolida result.json das rodadas em CSV/JSON e estatísticas por grupo."""
from __future__ import annotations

import csv
import json
import math
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"

FIELDS = [
    "run_id", "machine", "mode", "target_calls", "caps", "window_s", "call_duration_s",
    "qualification", "exploration", "tag", "shard_count", "classification", "limit_cause", "classification_reasons",
    "total_calls_created", "successful_calls", "failed_calls", "success_ratio",
    "caps_observed", "cps_observed", "active_avg", "active_min", "active_max",
    "setup_p99_ms", "setup_p95_ms", "setup_p50_ms", "setup_avg_ms", "setup_max_ms",
    "uac_sbc_retrans", "sbc_uas_retrans",
    "sbc_cpu_avg_pct", "rtpengine_cpu_avg_pct", "opensips_cpu_avg_pct",
    "rtpengine_core_avg_pct", "opensips_core_avg_pct",
    "gen_sipp_cpu_avg_pct", "sipp_single_core_pct",
    "sipp_uac_core_avg_pct", "sipp_uas_core_avg_pct", "sipp_max_process_core_pct",
    "sipp_processes_peak", "sipp_process_count", "fds_peak", "fds_peak_per_process",
    "sipp_fds_peak_per_process", "sipp_rtpcheck_warnings", "threads_peak", "threads_peak_per_process",
    "sipp_rss_peak_mb", "sipp_rss_total_peak_mb",
    "host_steal_avg_pct", "host_busy_avg_pct",
    "sbc_rss_peak_mb", "sbc_rss_growth_mb", "mem_available_min_mb", "swap_used_max_mb",
    "ctxt_per_s", "ng_sessions_max", "ng_transcoded_max", "ng_packetrate_max", "ng_byterate_max",
    "ng_managed_delta", "ng_relayedpackets_delta", "ng_relayedpacketerrors_delta",
    "ng_timeoutsessions_delta", "ng_forced_terminated_delta", "ng_calls_after_bye",
    "rtp_payload_types", "rtp_uac_to_sbc_flows", "rtp_sbc_to_uas_flows",
    "rtp_uas_to_sbc_flows", "rtp_sbc_to_uac_flows",
    "rtp_uac_to_sbc_packets", "rtp_sbc_to_uas_packets", "rtp_uas_to_sbc_packets", "rtp_sbc_to_uac_packets",
    "rtp_forward_loss_est", "rtp_reverse_loss_est", "rtp_unmatched_ingress_ssrcs",
    "rtp_forward_tail_missing", "rtp_reverse_tail_missing",
    "rtp_forward_matched_packets", "rtp_forward_delay_p50_ms", "rtp_forward_delay_p95_ms",
    "rtp_forward_delay_p99_ms", "rtp_forward_delay_max_ms",
    "rtp_uac_to_sbc_jitter_avg_ms", "rtp_sbc_to_uas_jitter_avg_ms",
    "rtp_uas_to_sbc_jitter_avg_ms", "rtp_sbc_to_uac_jitter_avg_ms",
    "rtp_packet_cap_hit", "rtp_capture_dropped",
    "network_lo_rx_bytes_per_s", "network_lo_tx_bytes_per_s",
    "udp_InErrors", "udp_RcvbufErrors", "udp_SndbufErrors",
    "started_utc", "ended_utc", "result_path",
]


def flatten(row: dict, result: dict, path: Path) -> dict:
    out = {key: "" for key in FIELDS}
    for key in FIELDS:
        if key in row:
            out[key] = row[key]
    out["classification"] = result.get("classification", "")
    out["limit_cause"] = result.get("limit_cause", "")
    out["exploration"] = bool(result.get("exploration")) or str(result.get("tag", "")).startswith("explore-")
    reasons = result.get("classification_reasons") or []
    out["classification_reasons"] = " | ".join(str(r) for r in reasons)
    out["started_utc"] = result.get("started_utc", "")
    out["ended_utc"] = result.get("ended_utc", "")
    out["result_path"] = path.relative_to(ROOT).as_posix()
    sip_detail = result.get("sip_pcap", {}).get("pairs", {}).get("uac_sbc", {})
    lat = sip_detail.get("setup_latency_ms", {})
    for key in ("p50", "p95", "p99", "avg", "max"):
        out[f"setup_{key}_ms"] = lat.get(key, "")
    ng_total = (result.get("ng_final") or {}).get("totalstatistics") or {}
    out["ng_forced_terminated_delta"] = ng_total.get("forcedterminatedsessions", "")
    sys_full = result.get("system_full") or {}
    net = (sys_full.get("network_lo") or {}).get("lo", {})
    out["network_lo_rx_bytes_per_s"] = net.get("rx_bytes_per_s", "")
    out["network_lo_tx_bytes_per_s"] = net.get("tx_bytes_per_s", "")
    udp = sys_full.get("udp_delta") or {}
    for key in ("InErrors", "RcvbufErrors", "SndbufErrors"):
        out[f"udp_{key}"] = udp.get(key, "")
    if isinstance(out["rtp_payload_types"], list):
        out["rtp_payload_types"] = ",".join(str(x) for x in out["rtp_payload_types"])
    return out


def numeric(value):
    try:
        if isinstance(value, bool):
            return None
        if value is None or value == "":
            return None
        number = float(value)
        if math.isnan(number):
            return None
        return number
    except (TypeError, ValueError):
        return None


def aggregate(rows: list[dict]) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("qualification") or row.get("exploration"):
            continue
        key = (row["machine"], row["mode"], str(row["target_calls"]), str(row["window_s"]))
        groups[key].append(row)
    out = []
    metrics = ["success_ratio", "caps_observed", "active_avg", "setup_p99_ms",
               "sbc_cpu_avg_pct", "rtpengine_cpu_avg_pct", "opensips_cpu_avg_pct",
               "rtpengine_core_avg_pct", "opensips_core_avg_pct",
               "gen_sipp_cpu_avg_pct", "sipp_single_core_pct", "sipp_max_process_core_pct",
               "host_steal_avg_pct", "host_busy_avg_pct",
               "sbc_rss_peak_mb", "sbc_rss_growth_mb", "ng_sessions_max", "ng_transcoded_max",
               "rtp_forward_delay_p99_ms", "rtp_forward_delay_max_ms",
               "rtp_forward_loss_est", "rtp_reverse_loss_est", "ng_relayedpacketerrors_delta"]
    for key, items in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1], int(kv[0][2]), float(kv[0][3]))):
        entry = {"machine": key[0], "mode": key[1], "target_calls": int(key[2]),
                 "window_s": float(key[3]), "runs": len(items),
                 "classification": "/".join(sorted({i["classification"] for i in items}))}
        for metric in metrics:
            values = [numeric(i.get(metric)) for i in items]
            values = [v for v in values if v is not None]
            if not values:
                continue
            entry[f"{metric}_mean"] = round(statistics.mean(values), 4)
            entry[f"{metric}_median"] = round(statistics.median(values), 4)
            entry[f"{metric}_min"] = round(min(values), 4)
            entry[f"{metric}_max"] = round(max(values), 4)
        out.append(entry)
    return out


def main() -> int:
    rows = []
    paths = sorted(RESULTS.rglob("result.json"))
    for path in paths:
        result = json.loads(path.read_text(encoding="utf-8"))
        row = result.get("metrics_row") or {}
        rows.append(flatten(row, result, path))
    rows.sort(key=lambda r: (str(r["machine"]), str(r["mode"]), int(r["target_calls"] or 0),
                             float(r["window_s"] or 0), str(r["started_utc"])))
    out_dir = RESULTS
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "summary.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in FIELDS})
    groups = aggregate(rows)
    if groups:
        keys = sorted({k for g in groups for k in g})
        with (out_dir / "groups.csv").open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=keys)
            writer.writeheader()
            writer.writerows(groups)
    summary = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "runs": len(rows),
        "qualification_runs": sum(1 for r in rows if r.get("qualification")),
        "exploration_runs": sum(1 for r in rows if r.get("exploration")),
        "official_runs": sum(1 for r in rows if not r.get("qualification") and not r.get("exploration")),
        "classifications": {c: sum(1 for r in rows if r["classification"] == c)
                            for c in sorted({r["classification"] for r in rows})},
        "groups": groups,
        "rows": [{k: r[k] for k in FIELDS if r[k] != ""} for r in rows],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                          encoding="utf-8")
    print(json.dumps({"runs": summary["runs"], "qualification_runs": summary["qualification_runs"],
                      "exploration_runs": summary["exploration_runs"],
                      "official_runs": summary["official_runs"],
                      "classifications": summary["classifications"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
