"""Summarize the native mixed SIP/RTP benchmark without publishing SIP identifiers."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess


SBC = "192.168.57.20"
INGRESS = {"192.168.57.10": "pcma", "192.168.57.11": "pcma_g729"}


def establishment(pcap, expected):
    fields = ("frame.time_relative", "ip.src", "ip.dst", "sip.Call-ID", "sip.CSeq.seq", "sip.Method", "sip.Status-Code")
    command = ["tshark", "-n", "-r", str(pcap), "-Y", 'sip.CSeq.method == "INVITE"',
               "-T", "fields", "-E", "occurrence=f"]
    command.extend(arg for field in fields for arg in ("-e", field))
    rows = subprocess.check_output(command, text=True, timeout=60)
    starts = {codec: {} for codec in INGRESS.values()}
    answers = {codec: {} for codec in INGRESS.values()}
    for row in rows.splitlines():
        timestamp, source, target, call, cseq, method, status = row.split("\t")
        if call and cseq and source in INGRESS and target == SBC and method == "INVITE":
            starts[INGRESS[source]].setdefault((call, cseq), float(timestamp))
        if call and cseq and source == SBC and target in INGRESS and status == "200":
            answers[INGRESS[target]].setdefault((call, cseq), float(timestamp))
    result = {}
    for codec, invites in starts.items():
        replies = answers[codec]
        if len(invites) != expected or invites.keys() != replies.keys():
            raise RuntimeError(f"{codec}: INVITE/200 pairs do not match {expected} calls")
        latency = sorted((replies[call] - start) * 1000 for call, start in invites.items())
        if latency[0] < 0:
            raise RuntimeError(f"{codec}: a final response predates its INVITE")
        result[codec] = {f"p{pct}_ms": round(latency[math.ceil(len(latency) * pct / 100) - 1], 3)
                         for pct in (50, 95, 99)}
    return result


def summarize(root):
    if (root / "exit-status").read_text().strip() != "0":
        raise RuntimeError("native benchmark did not exit successfully")
    if (root / "host.before").read_bytes() != (root / "host.after").read_bytes():
        raise RuntimeError("host network snapshot changed")
    results = []
    reference = None
    for index, line in enumerate((root / "results.tsv").read_text().splitlines(), start=1):
        mode, generator_status, sbc_status = line.split("\t")
        if mode not in ("individual", "batch") or (generator_status, sbc_status) != ("0", "0"):
            raise RuntimeError(f"native benchmark block {index} failed")
        case = root / f"{index}-{mode}"
        report = json.loads((case / "result.json").read_text())
        configuration = tuple(report[key] for key in ("seconds_per_class", "calls_per_second_per_class",
                                                        "affinity", "sha256", "postgres_cgroup"))
        if reference is None:
            reference = configuration
        if configuration != reference or report["evi_batch"] != (mode == "batch"):
            raise RuntimeError("benchmark conditions differ across modes")
        calls_per_class = report["seconds_per_class"] * report["calls_per_second_per_class"]
        calls = 2 * calls_per_class
        if not report["postgres_cgroup"] or report["postgres_cgroup"] == report["cgroup"]:
            raise RuntimeError(f"missing PostgreSQL cgroup isolation in block {index}")
        if report["postgres_delta"] != [5 * calls, calls, calls, 0] or report["media_sessions_remaining"] or report["generator"]["failures"]:
            raise RuntimeError(f"unexpected CDR counts or remaining media in block {index}")
        if (root / "pg.cpus").read_text().strip() != "2" or (case / "generator.cpus").read_text().strip() != "3":
            raise RuntimeError(f"unexpected CPU placement in block {index}")
        pcap = case / "generator/mixed.pcap"
        with pcap.open("rb") as evidence:
            digest = hashlib.file_digest(evidence, "sha256").hexdigest()
        if digest != report["generator"]["pcap_sha256"]:
            raise RuntimeError(f"unexpected PCAP hash in block {index}")
        result = {key: report[key] for key in ("cpu_usage_usec", "cpu_throttled_usec", "peak_memory_bytes",
                                                "peak_sessions", "cdr_events_while_media_active",
                                                "evi_backpressure_reports")}
        results.append({"block": index, "evi": mode, "calls": calls, "cdr": calls * 5,
                        "pcap_sha256": digest, "sip_establishment": establishment(pcap, calls_per_class), **result})
    if not results:
        raise RuntimeError("no native benchmark results")
    return {"seconds_per_class": reference[0], "cps_per_class": reference[1], "blocks": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(args.evidence), indent=2))
