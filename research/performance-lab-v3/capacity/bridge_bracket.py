#!/usr/bin/env python3
"""Verifica patamares exploratórios Bridge a 10 CAPS na reserva Ryzen."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

TOOLS = Path(__file__).resolve().parents[2] / "performance-lab-v2" / "tools"
sys.path.insert(0, str(TOOLS))
from analyze_epoll_matrix import load_round, number


PLAN = {
    "caps": 10, "window": 60, "sbc_cpus": "16,18,20,22", "gen_cpus": "24,26,28,30",
    "support_cpu": 14, "rtp_samples": 3,
}
BENCH = Path("/repo/benchmarks/capacity-cps10")


def verified_digest(directory, metadata):
    name = metadata.get("path") or ""
    path = directory / name
    if Path(name).name != name or not path.is_file() or path.stat().st_size != metadata.get("bytes"):
        return None
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return digest if digest == metadata.get("sha256") else None


def inspect(directory, target, *, scenario="control", plan=PLAN):
    result, cpu, reasons = load_round(directory, scenario, {**plan, "calls": target, "finalist": True})
    if result is None:
        return {"target": target, "status": "UNAVAILABLE", "reasons": reasons}
    if result.get("bridge_engine_sched_diagnostic") or result.get("rtpengine_p6_diagnostic"):
        reasons.append("rodada com tracefs diagnóstico, inelegível para a fronteira de capacidade")
    caps = number(result.get("metrics_row", {}).get("caps_observed"))
    if caps is None or abs(caps - plan["caps"]) > 0.02 * plan["caps"]:
        reasons.append("CAPS observado fora de 2% do plano ou indisponível")
    sip_digest = verified_digest(directory, result.get("capture_file") or {})
    sip_log = directory / "capture.log"
    if (not sip_digest or not sip_log.is_file()
            or "0 packets dropped by kernel" not in sip_log.read_text().splitlines()):
        reasons.append("captura SIP sem hash ou prova de zero descartes")
    window = result.get("window", {})
    window_start, window_end = number(window.get("start_epoch")), number(window.get("end_epoch"))
    previous_end = window_start
    seen_files, seen_digests, covered_slots = set(), set(), set()
    slot_count = plan["rtp_samples"]
    slot_width = plan["window"] / slot_count
    captures = []
    for index, sample in enumerate(result.get("rtp_samples", []), 1):
        metadata = sample.get("capture_file") or {}
        name = metadata.get("path") or ""
        digest = verified_digest(directory, metadata)
        if not digest:
            reasons.append(f"amostra {index}: PCAP indisponível ou hash divergente")
            continue
        if name in seen_files or digest in seen_digests:
            reasons.append(f"amostra {index}: PCAP duplicado")
        seen_files.add(name)
        seen_digests.add(digest)
        start, end = number(sample.get("start_epoch")), number(sample.get("end_epoch"))
        if (None in (window_start, window_end, previous_end, start, end)
                or not previous_end <= start < end <= window_end
                or not 0 <= start - window_start < plan["window"]):
            reasons.append(f"amostra {index}: posição ou sobreposição incompatível com a janela")
        else:
            slot = int((start - window_start) / slot_width)
            covered_slots.add(slot)
            previous_end = end
        first_at, last_at = number(sample.get("first_at")), number(sample.get("last_at"))
        if first_at is None or last_at is None or not 1 <= last_at - first_at <= 3:
            reasons.append(f"amostra {index}: duração RTP fora de 1–3 s")
        delays = sample.get("forwarding_delay_by_direction_ms", {})
        directional_p99 = {
            direction: number(delays.get(direction, {}).get("p99")) for direction in ("forward", "reverse")
        }
        if any(value is None or not 0 <= value <= 5 for value in directional_p99.values()):
            reasons.append(f"amostra {index}: falta p99 ≤5 ms nas duas direções")
        captures.append({
            "path": name, "sha256": digest, "rtp_internal_p99_ms": directional_p99,
            "jitter_ms_avg_per_flow": {
                leg: values.get("jitter_ms_avg_per_flow") for leg, values in sample.get("directions", {}).items()
            },
            "matched_packets": sample.get("matched_packets"),
            "unmatched_ingress_ssrcs": sample.get("unmatched_ingress_ssrcs"),
            "forward_tail_missing": sample.get("forward_tail_missing"),
            "reverse_tail_missing": sample.get("reverse_tail_missing"),
        })
    missing_slots = set(range(slot_count)) - covered_slots
    if missing_slots:
        slots = ", ".join(str(slot + 1) for slot in sorted(missing_slots))
        reasons.append(f"trechos RTP sem amostra com hash e janela válidos: {slots}")
    return {
        "target": target, "status": "PASS_EXPLORATORIO" if not reasons else "REVISAR",
        "runner_classification": result.get("classification"), "start_utc": result.get("started_utc"),
        "end_utc": result.get("ended_utc"), "reasons": reasons, "cpu_single_core_pct": cpu,
        "sip_pcap_sha256": sip_digest, "captures": captures,
        "metrics": {name: result["metrics_row"].get(name) for name in (
            "successful_calls", "active_avg", "caps_observed", "setup_p99_ms", "sbc_rss_peak_mb",
            "sipp_max_process_core_pct", "sipp_fds_peak_per_process", "ng_calls_after_bye",
        )},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("targets", nargs="+", type=int)
    parser.add_argument("--audit-existing", action="store_true")
    args = parser.parse_args()
    if args.targets != sorted(set(args.targets)) or args.targets[0] < 1:
        parser.error("os patamares precisam ser positivos, distintos e crescentes")
    out = args.output.resolve()
    if not args.audit_existing:
        if not out.is_relative_to(BENCH / "results") or sorted(os.listdir("/sys/class/net")) != ["lo"]:
            parser.error("use o contêiner isolado do Ryzen e grave sob benchmarks/capacity-cps10/results")
        out.mkdir(parents=True, exist_ok=False)
        (out / "plan.json").write_text(json.dumps({**PLAN, "targets": args.targets}, indent=2) + "\n")
    env = os.environ.copy()
    for key in ("LUMINOR_RTPENGINE_EXTRA_ARGS", "LUMINOR_RTPENGINE_IO_URING_BUFFERS"):
        env.pop(key, None)
    for target in args.targets:
        path = out if args.audit_existing and len(args.targets) == 1 else out / f"c{target}"
        if not args.audit_existing:
            cmd = [
                "bash", str(BENCH / "scripts/local_experiment.sh"), "--machine", "ryzen", "--mode", "bridge",
                "--run-id", f"p10-c{target}", "--calls", str(target), "--caps", str(PLAN["caps"]),
                "--window", str(PLAN["window"]), "--settle", "5", "--shards", "2", "--sbc-cpus", PLAN["sbc_cpus"],
                "--gen-cpus", PLAN["gen_cpus"], "--tcpdump-cpu", str(PLAN["support_cpu"]),
                "--rtpengine-threads", "32", "--expect-poller-threads", "32", "--expect-media-epolls", "1",
                "--capture", "sip", "--rtp-capture", "sample", "--rtp-sample-count", str(PLAN["rtp_samples"]),
                "--keep-full-pcap", "--strict-measurement", "--exploration", "--out", str(path),
            ]
            with (out / f"c{target}.log").open("xb") as log:
                status = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
        summary = inspect(path, target)
        if not args.audit_existing:
            summary["runner_exit_code"] = status
            (out / f"c{target}.audit.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary), flush=True)
        if summary["status"] != "PASS_EXPLORATORIO" or (not args.audit_existing and status != 0):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
