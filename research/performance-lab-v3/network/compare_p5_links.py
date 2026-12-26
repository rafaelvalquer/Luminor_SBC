#!/usr/bin/env python3
"""Compara braços veth e VirtIO do controle P5 de drenagem."""

import argparse
from bisect import bisect_left, bisect_right
import json
from pathlib import Path


ARM_ORDER = (("1-V", "veth"), ("2-Q", "virtio"), ("3-Q", "virtio"), ("4-V", "veth"))
PAIR_ORDER = (("1-V", "2-Q"), ("4-V", "3-Q"))
HASHES = ("opensips", "rtpengine", "sipp")
EXPECTED_PLAN = (480, 12.8, 160, 30, 10)
SAMPLE_LIMIT_S = 2.5


def read(root, name):
    return json.loads((root / name).read_text(encoding="utf-8"))


def load_identity(link, inputs):
    if link == "veth":
        schedule = inputs["schedule"]
        plan = (schedule["total_calls"], schedule["call_duration_s"], schedule["rtp_quiet_ms"],
                schedule["planned_window_s"], inputs["parameters"]["caps"])
        shards = inputs["parameters"]["shards"]
        hashes = [inputs["hashes_inputs"][name] for name in HASHES]
        hashes.append(inputs["opensips_rtpengine_module"]["sha256"])
        hashes += [inputs["fixtures"][role]["sha256"] for role in ("uac", "uas")]
    else:
        plan = (inputs["expected_calls"], inputs["call_seconds"], inputs["rtp_quiet_ms"],
                inputs["window_seconds"], inputs["target_caps"])
        shards = inputs["shards"]
        hashes = [inputs["sha256"][name] for name in (*HASHES, "rtpengine.so", "uac.alaw", "uas.alaw")]
    pairs = [(row["index"], row["uac_ip"], row["uas_ip"], row["called_number"]) for row in shards]
    return {"plan": plan, "pairs": pairs, "hashes": hashes}


def read_occupancy(path):
    samples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[1] == "sample":
            samples.append({"at": float(fields[0]), "foreign": 0, "local_pids": set()})
        elif len(fields) == 4 and fields[2] == "foreign":
            samples[-1]["foreign"] += 1
        elif len(fields) == 4 and fields[2:] == ["local", "qemu-system-x86"]:
            samples[-1]["local_pids"].add(int(fields[1]))
    return samples


def occupancy(samples, envelope, link):
    uncovered = {"eligible": False, "samples": 0, "foreign": None, "local_qemu_pids": [], "max_sample_gap_s": None}
    if envelope is None or not samples:
        return uncovered
    start, stop = envelope
    times = [sample["at"] for sample in samples]
    left, right = bisect_right(times, start) - 1, bisect_left(times, stop)
    if left < 0 or right >= len(samples) or left >= right:
        return uncovered
    gap = max(times[index + 1] - times[index] for index in range(left, right))
    covered = samples[left:right + 1]
    total_foreign = sum(sample["foreign"] for sample in covered)
    local_pids = set().union(*(sample["local_pids"] for sample in covered))
    local_valid = not local_pids if link == "veth" else (
        len(local_pids) == 1 and len(covered) > 2
        and all(sample["local_pids"] == local_pids for sample in covered[1:-1])
    )
    return {
        "eligible": total_foreign == 0 and gap <= SAMPLE_LIMIT_S and local_valid,
        "samples": len(covered), "foreign": total_foreign, "local_qemu_pids": sorted(local_pids),
        "max_sample_gap_s": round(gap, 3),
    }


def bridge_metrics(link, audited, drain):
    sip, rtp = audited["sip"], audited["rtp"]
    result = {
        "calls": audited["calls"], "capture_packets_per_side": audited["capture_packets_each_side"],
        "pcma_window_pairs": sum(row["matched"] for row in audited["pcma"]),
        "pcma_full_pairs": drain["egress_packets"], "min_quiet_us": drain["minimum_observed_quiet_us"],
        "rtp_p99_ms": rtp["forwarding_delay_ms"]["p99"],
        "max_jitter_ms": max(row["jitter_ms_max_per_flow"] for row in rtp["directions"].values()),
    }
    if link == "veth":
        return {
            **result, "sip_p99_ms": sip["setup_p99_ms"], "rtpengine_cpu_core_pct": sip["rtpengine_core_avg_pct"],
            "caps_observed": sip["caps_observed"], "active_calls_avg": sip["active_avg"],
            "sbc_rss_mib": sip["sbc_rss_peak_mb"],
            "wire_period_max_error_ms": audited["phase_proof"]["stagger"]["max_period_error_ms"],
        }
    system = audited["system"]
    return {
        **result, "sip_p99_ms": sip["ingress"]["setup_latency_ms"]["p99"],
        "caps_observed": sip["ingress"]["caps_observed"], "active_calls_avg": sip["ingress"]["active_calls"]["avg"],
        "rtpengine_cpu_core_pct": system["cpu"]["rtpengine_process_core_avg_pct"],
        "sbc_rss_mib": round(system["sbc_rss_peak_bytes"] / 1048576, 2),
        "wire_period_max_error_ms": sip["stagger"]["max_period_error_ms"],
    }


def collect_arm(root, arm, link, start, stop, status, entire_occupancy):
    runtime = read(root, f"{arm}-runtime.json")
    if (runtime["arm"], runtime["link"], runtime["archive_status"]) != (arm, link, status):
        raise ValueError(f"status arquivado divergente no braço {arm}")
    envelope = runtime["ng_call_envelope"]
    if envelope is not None and not start <= envelope[0] < envelope[1] <= stop:
        raise ValueError(f"ciclos NG fora do intervalo do braço {arm}")
    observed = occupancy(entire_occupancy, envelope, link)
    path = root / f"{arm}-inputs.json"
    identity = load_identity(link, read(root, path.name)) if path.is_file() else None
    result = {"link": link, "status": status, "occupancy": observed, "metrics": None, "identity": identity}
    if status:
        return result
    audited = read(root, f"{arm}-audit.json")
    drain = audited["delete_drain"] if link == "veth" else read(root / arm, "delete-drain.json")
    replay_gates = {"audit"} if link == "veth" else {"audit", "cadence", "load-audit", "egress-gap", "delete-drain"}
    if (identity is None or identity["plan"] != EXPECTED_PLAN or len(identity["pairs"]) != 4
            or runtime["ng_calls"] != 480 or audited["status"] != "PASS" or drain["status"] != "PASS"
            or runtime["run_status"] != 0
            or any(runtime["replay"].get(gate) != 0 for gate in replay_gates)):
        raise ValueError(f"gate inconsistente no braço {arm}")
    result["metrics"] = bridge_metrics(link, audited, drain)
    return result


def compare_pair(veth, virtio):
    reasons = []
    if veth["status"] or virtio["status"]:
        reasons.append("gate_funcional")
    if not veth["occupancy"]["eligible"] or not virtio["occupancy"]["eligible"]:
        reasons.append("ocupacao_da_bancada")
    if veth["identity"] is not None and virtio["identity"] is not None and veth["identity"] != virtio["identity"]:
        reasons.append("insumos")
    if veth["metrics"] and virtio["metrics"]:
        v, q = veth["metrics"], virtio["metrics"]
        if (v["calls"] != 480 or q["calls"] != 480 or v["pcma_full_pairs"] != 614400
                or q["pcma_full_pairs"] != 614400 or not v["pcma_window_pairs"]
                or abs(q["pcma_window_pairs"] / v["pcma_window_pairs"] - 1) > 0.01):
            reasons.append("carga_de_midia")
    result = {"eligible": not reasons, "excluded_by": reasons}
    if not reasons:
        result["virtio_minus_veth"] = {
            key: round(virtio["metrics"][key] - veth["metrics"][key], 3) for key in (
                "sip_p99_ms", "rtp_p99_ms", "max_jitter_ms", "rtpengine_cpu_core_pct",
                "sbc_rss_mib", "wire_period_max_error_ms"
            )
        }
    return result


def summarize(root):
    observed = read_occupancy(root / "occupancy.log")
    arms = {}
    previous_stop = 0
    lines = (root / "arm-status").read_text(encoding="utf-8").splitlines()
    for expected, line in zip(ARM_ORDER, lines, strict=True):
        arm, link, start, stop, status = line.split()
        start, stop = float(start), float(stop)
        if (arm, link) != expected or not previous_stop <= start < stop:
            raise ValueError(f"ordem ABBA inválida no braço {arm}")
        arms[arm] = collect_arm(root, arm, link, start, stop, int(status), observed)
        previous_stop = stop
    return {
        "arms": arms,
        "pairs": [{"veth": v, "virtio": q, **compare_pair(arms[v], arms[q])} for v, q in PAIR_ORDER],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    try:
        print(json.dumps(summarize(parser.parse_args().evidence), indent=2))
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
