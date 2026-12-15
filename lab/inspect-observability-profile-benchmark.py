"""Verify the mixed Essential/Standard/Diagnostic benchmark and report per-profile metrics."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
from statistics import median


BLOCKS = (
    ("e1", "essential"), ("s1", "standard"), ("d1", "diagnostic"),
    ("d2", "diagnostic"), ("s2", "standard"), ("e2", "essential"),
)
CONDITIONS = ("seconds_per_class", "calls_per_second_per_class", "affinity", "evi_batch",
              "sha256", "media_session_sampler", "link")
METRICS = (
    "cpu_usage_usec", "cpu_throttled_usec", "peak_memory_bytes", "peak_sessions",
    "cdr_journal_bytes", "routing_journal_bytes", "postgres_wal_bytes", "evi_backpressure_reports",
)


def summarize(root, *, diagnostic=False):
    adjacent = Path(__file__).resolve().parent
    checked_bytes = runpy.run_path(str(adjacent / "inspect-cdr-format-benchmark.py"))["checked_bytes"]
    establishment = runpy.run_path(str(adjacent / "inspect-routing-benchmark-native.py"))["establishment"]
    exits = json.loads((root / "block-exits.json").read_text(encoding="utf-8-sig"))
    if [(row["block"], row["profile"]) for row in exits] != list(BLOCKS):
        raise ValueError("Expected six Essential/Standard/Diagnostic mirror blocks")
    series_exit = int(any(row["generator"] or row["sbc"] for row in exits))
    if series_exit and not diagnostic:
        raise ValueError("Expected six successful Essential/Standard/Diagnostic mirror blocks")
    results = []
    reference = None
    configs = {}
    for outcome in exits:
        block, profile = outcome["block"], outcome["profile"]
        case = root / block
        report = json.loads((case / "result.json").read_text(encoding="utf-8"))
        config = checked_bytes(case / "opensips.cfg", report["opensips_config_sha256"])
        trunks = json.loads(checked_bytes(case / "trunks.json", report["profile_sha256"]))
        if report["observability_profile"] != profile or report["cdr_format"] != "v2":
            raise ValueError(f"Unexpected runtime profile or journal format in {block}")
        essential = profile == "essential"
        expected_level = "essential" if essential else "standard"
        expected_policy = {"level": expected_level, "cdr_journal_format": "v2"}
        if not essential:
            expected_policy["sip_ladder_trunks"] = ["pbx"]
        if trunks.pop("observability") != expected_policy:
            raise ValueError(f"Unexpected compiled observability policy in {block}")
        normalized = config.replace(f"/bench-state/{block}/".encode(), b"/bench-state/BLOCK/")
        if configs.setdefault(expected_level, normalized) != normalized:
            raise ValueError(f"Compiled artifact differs within policy {expected_level} in {block}")
        features = (b'loadmodule "proto_hep.so"', b"E_LUMINOR_ROUTING_ATTEMPT")
        if any((flag in normalized) == essential for flag in features):
            raise ValueError(f"Unexpected HEP or Routing Trace instrumentation in {block}")
        conditions = (trunks, *(report[key] for key in CONDITIONS))
        if reference is None:
            reference = conditions
        if conditions != reference:
            raise ValueError(f"Benchmark conditions differ in {block}")
        per_class = report["seconds_per_class"] * report["calls_per_second_per_class"]
        calls = per_class * 2
        if report["postgres_delta"] != [5 * calls, calls, 0 if essential else calls, 0]:
            raise ValueError(f"Unexpected CDR or Routing Trace projection in {block}")
        if report["media_sessions_remaining"]:
            raise ValueError(f"RTPengine retained sessions after {block}")
        traces = 0 if essential else per_class
        messages = 10 * traces
        ladder = report["sip_ladder"]
        if (ladder["traces"], ladder["messages"], ladder["diagnostic_messages"]) != (
            traces, messages, messages if profile == "diagnostic" else 0
        ):
            raise ValueError(f"Unexpected SIP Ladder projection in {block}")
        generator = report["generator"]
        expected_exit = int(bool(generator["failures"]))
        if outcome["generator"] != expected_exit or outcome["sbc"] != expected_exit:
            raise ValueError(f"Inconsistent or incomplete generator failure evidence in {block}")
        pcap = case / "generator/mixed.pcap"
        with pcap.open("rb") as capture:
            if hashlib.file_digest(capture, "sha256").hexdigest() != generator["pcap_sha256"]:
                raise ValueError(f"PCAP hash mismatch in {block}")
        results.append({
            "block": block, "profile": profile, "calls": calls, "postgres_delta": report["postgres_delta"],
            "sip_ladder": ladder, "pcap_sha256": generator["pcap_sha256"],
            "exit": expected_exit, "generator_failures": generator["failures"],
            "sip_establishment": establishment(pcap, per_class),
            **{key: report[key] for key in METRICS},
        })
    summary = {
        "seconds_per_class": reference[1], "cps_per_class": reference[2], "sbc_affinity": reference[3],
        "evi_batch": reference[4], "blocks": results, "series_exit": series_exit,
    }
    if not series_exit:
        summary["medians"] = {
            profile: {key: median(row[key] for row in results if row["profile"] == profile) for key in METRICS}
            for profile in ("essential", "standard", "diagnostic")
        }
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--diagnostic", action="store_true",
                        help="report complete failed blocks and preserve the nonzero series status")
    args = parser.parse_args()
    summary = summarize(args.evidence, diagnostic=args.diagnostic)
    print(json.dumps(summary, indent=2))
    raise SystemExit(summary["series_exit"])
