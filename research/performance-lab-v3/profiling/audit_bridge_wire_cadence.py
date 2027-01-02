"""Prepare and summarize the header-only Bridge egress cadence replay."""

import argparse
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import sys

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB / "capacity"))
from audit_bridge_pause_drain import digest, shard_routes
from audit_guest_clock import inspect


def manifest(path):
    return dict(reversed(line.split("  ", 1)) for line in path.read_text().splitlines())


def microseconds(stamp):
    return round(stamp * 1_000_000)


def inputs(run):
    wire = run / "wire"
    bridge = run / "bridge"
    expected = manifest(wire / "manifest.sha256")
    file = wire / "rtp-headers.pcap.gz"
    log_path = wire / "rtp-headers.log"
    recorder_path = wire / "recorder.json"
    result_path = bridge / "result.json"
    if (digest(log_path) != expected[log_path.name] or digest(recorder_path) != expected[recorder_path.name]
            or digest(result_path) != manifest(bridge / "manifest.sha256")[result_path.name]):
        raise ValueError("Manifesto de entrada divergente")
    log = log_path.read_text()
    capture_counts = re.findall(r"(?m)^([0-9]+) packets captured$", log)
    if len(capture_counts) != 1 or not re.search(r"(?m)^0 packets dropped by kernel$", log):
        raise ValueError("Captura incompleta ou com descarte")
    recorder = json.loads(recorder_path.read_bytes())
    result = json.loads(result_path.read_bytes())
    start, end = (result["window"][name] for name in ("start_epoch", "end_epoch"))
    if (not recorder["capture_complete"] or recorder["tcpdump_exit_code"] != 0
            or recorder["format"] != "gzip" or recorder["snaplen"] != 96
            or recorder["pcap_bytes"] != file.stat().st_size
            or not recorder["started_epoch"] < start < end < recorder["ended_epoch"]
            or result["mode"] != "bridge" or len(result["p4"]["daemons"]) != 2):
        raise ValueError("Executor, captura ou topologia fora do escopo Bridge 2×2")
    daemons = {row["ng_port"]: row for row in result["p4"]["daemons"]}
    peers = [
        {"Address": int(IPv4Address(address)), "NG": ng, "Caller": caller,
         "PortMin": daemons[ng]["port_min"], "PortMax": daemons[ng]["port_max"]}
        for _, ng, uac, uas in shard_routes(result) for address, caller in ((uac, True), (uas, False))
    ]
    return {"SHA256": expected[file.name], "Records": int(capture_counts[0]),
            "StartUS": microseconds(start), "EndUS": microseconds(end),
            "SBC": int(IPv4Address("192.168.56.20")), "Peers": peers}, result


def overlaps(a, b, threshold):
    i = j = 0
    while i < len(a) and j < len(b):
        one, two = a[i], b[j]
        start, end = max(one["StartUS"], two["StartUS"]), min(one["EndUS"], two["EndUS"])
        if end - start >= threshold:
            yield start, end
        if one["EndUS"] <= two["EndUS"]:
            i += 1
        else:
            j += 1


def intersects(start, end, regions):
    return any(left < end and start < right for left, right in regions)


def summarize(run, observations_path):
    control, result = inputs(run)
    start = control["StartUS"]
    clock = inspect(run / "bridge", 0.25)
    changes = [(microseconds(row["wall_before_epoch"]), microseconds(row["wall_after_epoch"]))
               for row in clock["changes"]]
    samples = [tuple(map(microseconds, row["payload_window_epoch"])) for row in result["rtp_samples"]]
    ports = sorted({row["NG"] for row in control["Peers"]})
    candidate_gaps = {}
    legs = {}
    observations = json.loads(observations_path.read_bytes())
    for row in observations:
        key = (row["NG"], row["Direction"])
        gaps = row["Gaps"] or []
        usable = [gap for gap in gaps if gap["IngressRecords"] >= 10
                  and not intersects(gap["StartUS"], gap["EndUS"], changes)]
        candidate_gaps[key] = sorted(usable, key=lambda gap: gap["StartUS"])
        legs[f"{key[0]}/{key[1]}"] = {
            "ingress_headers": row["IngressRecords"], "egress_headers": row["EgressRecords"],
            "backward_timestamps": row["BackwardRecords"], "egress_gaps_at_least_5ms": len(gaps),
            "diagnostic_gaps_with_ingress_outside_clock_intervals": len(usable),
        }
    joint = {}
    for direction in ("forward", "reverse"):
        a, b = (candidate_gaps[(port, direction)] for port in ports)
        shared = [{
            "start_after_sustained_us": left - start, "duration_us": right - left,
            "intersects_rtp_payload_recut": intersects(left, right, samples),
        } for left, right in overlaps(a, b, 5000)]
        joint[direction] = {
            "episodes": len(shared),
            "outside_rtp_payload_recuts": sum(not row["intersects_rtp_payload_recut"] for row in shared),
            "longest": sorted(shared, key=lambda row: row["duration_us"], reverse=True)[:12],
        }
    return {
        "scope": "offline_wire_headers_unpaired_cadence",
        "capacity_eligible": False,
        "run_suffix": run.name.rsplit("-", 1)[-1],
        "capture_sha256": control["SHA256"],
        "verified_capture_records": control["Records"],
        "result_sha256": clock["inputs_sha256"]["result.json"],
        "sampler_sha256": clock["inputs_sha256"]["sampler.jsonl"],
        "observations_sha256": digest(observations_path),
        "selection": {"bin_us": 1000, "minimum_overlap_us": 5000, "minimum_ingress_per_full_leg_gap": 10},
        "legs": legs, "same_direction_overlap": joint,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--summarize", type=Path)
    args = parser.parse_args()
    result = summarize(args.run, args.summarize) if args.summarize else inputs(args.run)[0]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
