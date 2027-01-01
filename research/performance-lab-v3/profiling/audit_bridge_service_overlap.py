"""Cruza os intervalos de atraso RTP com as sondas CDR e Console já arquivadas."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import sys

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / "benchmarks/capacity-cps10/generator"))
from audit_g729_rtp_backlog import collect, match_summary


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def audit(root):
    bridge = root / "bridge"
    result_path = bridge / "result.json"
    result = read(result_path)
    manifest = dict(reversed(row.split("  ", 1)) for row in (bridge / "manifest.sha256").read_text().splitlines())
    result_hash = digest(result_path)
    if manifest["result.json"] != result_hash or result["mode"] != "bridge":
        raise ValueError("Resultado incompatível com o manifesto Bridge")
    zero = result["window"]["start_epoch"]
    rel = lambda stamp: round((stamp - zero)*1000, 3)
    svc = result["p4_full_services"]
    intervals = {
        name: (svc[name]["query_start_epoch"], svc[name]["query_end_epoch"])
        for name in ("cdr_at_window_start", "active_cdr")
    }
    intervals["console_supervisor_envelope"] = svc["console_start_epoch"], svc["console_seen_by_epoch"]
    if any(high < low for low, high in intervals.values()):
        raise ValueError("Limites administrativos invertidos")
    peers = {shard[role]:(shard["index"], direction) for shard in result["parameters"]["shards"]
             for direction, role in enumerate(("uac_ip", "uas_ip"))}
    ports = {row["set_id"]:(row["port_min"], row["port_max"]) for row in result["p4"]["daemons"]}
    daemons = {index:ports[result["p4"]["ingress_trunk_sets"][f"pbx_{index}"]] for index, _ in peers.values()}
    recuts = []
    for sample in result["rtp_samples"]:
        info = sample["capture_file"]
        path = bridge / Path(info["path"]).name
        pcap_hash = digest(path)
        if (pcap_hash != info["sha256"] or pcap_hash != manifest[path.name]
                or sample["capture_log_dropped"] != "0 packets dropped by kernel" or sample["packet_cap_hit"]):
            raise ValueError("Recorte não íntegro")
        start, end = sample["payload_window_epoch"]
        by_flow, ambiguous, inversions = collect(path, (start,end), peers, daemons, payload_type=8)
        pairs = [row for flow in by_flow.values() for row in flow]
        delayed = [(ingress[0], egress[0]) for ingress, egress in pairs if egress[0] - ingress[0] > 0.005]
        peak = match_summary(pairs, start, end-start)
        peak_at = rel(start + peak["peak_pending_after_window_ms"]/1000)
        def overlaps(a, b, margin):
            return any(a <= high + margin and b >= low - margin for low,high in intervals.values())
        recuts.append({
            "pcap_sha256": pcap_hash,
            "recut_ms": [rel(start), rel(end)],
            "p99_by_direction_ms": {direction: stats["p99"] for direction, stats in sample["forwarding_delay_by_direction_ms"].items()},
            "matched_rtp": len(pairs),
            "ambiguous_keys_excluded": len(ambiguous),
            "clock_inversions_excluded": inversions,
            "delayed_pairs_above_5ms": len(delayed),
            "delayed_pairs_outside_observed_service_intervals": sum(not overlaps(a,b,0) for a,b in delayed),
            "delayed_pairs_outside_intervals_with_2ms_margin": sum(not overlaps(a,b,.002) for a,b in delayed),
            "delayed_first_ingress_ms": rel(min(a for a,b in delayed)) if delayed else None,
            "delayed_last_egress_ms": rel(max(b for a,b in delayed)) if delayed else None,
            "peak_pending": peak["peak_pending_matches"],
            "peak_ms": peak_at,
        })
    return {
        "run_id": root.name.split("-")[-1],
        "result_sha256": result_hash,
        "instances": len(ports),
        "service_intervals_after_sustained_ms": {name:[rel(a),rel(b)] for name,(a,b) in intervals.items()},
        "recuts": recuts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path, help="Diretórios das rodadas arquivadas")
    args = parser.parse_args()
    print(json.dumps({
        "scope": "Pares RTP Bridge c1000/120s e intervalos instrumentados do CDR e do Console",
        "public_clock": "timestamps realtime da mesma rodada",
        "threshold_ms": 5,
        "interval_guard_ms": 2,
        "runs": [audit(run) for run in args.runs],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
