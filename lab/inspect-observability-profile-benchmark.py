"""Verify mixed observability, EVI batch and native media benchmarks."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import runpy
from statistics import median


BLOCKS = (
    ("e1", "essential"), ("s1", "standard"), ("d1", "diagnostic"),
    ("d2", "diagnostic"), ("s2", "standard"), ("e2", "essential"),
)
EVI_BLOCKS = (("a1", "off"), ("b1", "on"), ("b2", "on"), ("a2", "off"))
MEDIA_RATE_TOLERANCE = 0.02
CONDITIONS = ("seconds_per_class", "calls_per_second_per_class", "affinity", "evi_batch",
              "sha256", "media_session_sampler", "link")
METRICS = (
    "cpu_usage_usec", "cpu_throttled_usec", "peak_memory_bytes", "peak_sessions",
    "cdr_journal_bytes", "routing_journal_bytes", "postgres_wal_bytes", "evi_backpressure_reports",
)


def normalize_media_config(config, enabled):
    attempt = (b'        if (!rtp_relay_media_attempt("fixture-node", $shv(cdr_generation), '
               b'$var(cdr_call), $var(cdr_attempt))) {\n'
               b'            xlog("L_DBG", "CDR media attempt binding unavailable\\n");\n'
               b'        }\n')
    parameter = b'modparam("rtp_relay", "media_observations", 1)\n'
    subscriptions = [line for line in config.splitlines(keepends=True) if b'E_LUMINOR_MEDIA_OBSERVATION' in line]
    if not enabled:
        if subscriptions or parameter in config or b"rtp_relay_media_attempt" in config:
            raise ValueError("media observation configuration was active in the control")
        return config
    routing = [line for line in config.splitlines(keepends=True) if b'subscribe_event("E_LUMINOR_ROUTING_ATTEMPT"' in line]
    if (len(routing) != 1 or subscriptions != [routing[0].replace(b"ROUTING_ATTEMPT", b"MEDIA_OBSERVATION")]
            or config.count(parameter) != 1 or config.count(attempt) != 1):
        raise ValueError("unexpected delta in the media observation configuration")
    return config.replace(parameter, b"", 1).replace(subscriptions[0], b"", 1).replace(attempt, b"", 1)


def summarize(root, *, diagnostic=False, compare_evi_batch=False, compare_media_observations=False):
    adjacent = Path(__file__).resolve().parent
    checked_bytes = runpy.run_path(str(adjacent / "inspect-cdr-format-benchmark.py"))["checked_bytes"]
    establishment = runpy.run_path(str(adjacent / "inspect-routing-benchmark-native.py"))["establishment"]
    exits = json.loads((root / "block-exits.json").read_text(encoding="utf-8-sig"))
    if compare_evi_batch or compare_media_observations:
        comparison = "evi_batch" if compare_evi_batch else "media_observations"
        group_key = "batch" if compare_evi_batch else "media_observations"
        description = f"A–B–B–A Standard {comparison}"
        if ([(row["block"], row[group_key]) for row in exits] != list(EVI_BLOCKS)
                or any(row["profile"] != "standard" for row in exits)):
            raise ValueError(f"Expected {description} blocks")
    else:
        description = "six Essential/Standard/Diagnostic mirror"
        if [(row["block"], row["profile"]) for row in exits] != list(BLOCKS):
            raise ValueError(f"Expected {description} blocks")
    series_exit = int(any(row["generator"] or row["sbc"] for row in exits))
    if series_exit and not diagnostic:
        raise ValueError(f"Expected successful {description} blocks")
    results = []
    reference = None
    configs = {}
    sipp_hash = None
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
        if compare_media_observations:
            enabled = outcome[group_key] == "on"
            if report["media_observations"] is not enabled:
                raise ValueError(f"Unexpected media observation mode in {block}")
            normalized = normalize_media_config(normalized, enabled)
        if configs.setdefault(expected_level, normalized) != normalized:
            raise ValueError(f"Compiled artifact differs within policy {expected_level} in {block}")
        features = (b'loadmodule "proto_hep.so"', b"E_LUMINOR_ROUTING_ATTEMPT")
        if any((flag in normalized) == essential for flag in features):
            raise ValueError(f"Unexpected HEP or Routing Trace instrumentation in {block}")
        fields = CONDITIONS
        if compare_evi_batch:
            if report["evi_batch"] is not (outcome["batch"] == "on"):
                raise ValueError(f"Unexpected EVI batch mode in {block}")
            fields = tuple(key for key in CONDITIONS if key != "evi_batch")
        if compare_evi_batch or compare_media_observations:
            generator_line = (case / "generator.log").read_text(encoding="utf-8").partition("\n")[0]
            identity = re.match(r"([a-f0-9]{64})  /tmp/generator-bin/sipp$", generator_line)
            if identity is None:
                raise ValueError(f"SIPp binary identity is missing in {block}")
            if sipp_hash is None:
                sipp_hash = identity[1]
            elif sipp_hash != identity[1]:
                raise ValueError(f"SIPp binary differs in {block}")
        conditions = (trunks, *(report[key] for key in fields))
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
        media_cost = {}
        if compare_media_observations:
            expected_media = dict.fromkeys(("pbx", "pbx_transcode"), per_class if enabled else 0)
            if (report["media_observation_count"] != (calls if enabled else 0)
                    or report["media_observations_by_ingress"] != expected_media):
                raise ValueError(f"Media observation projection did not reconcile in {block}")
            if bool(report["media_observation_journal_bytes"]) != enabled:
                raise ValueError(f"Unexpected media journal bytes in {block}")
            media_cost = {key: report.get(key) for key in
                          ("media_observation_count", "media_observation_journal_bytes",
                           "media_observations_by_ingress", "media_writer_cpu_ticks", "media_writer_counters")}
            ticks = report["media_writer_cpu_ticks"]
            clock = report["media_writer_clock_ticks_per_second"]
            counters = report["media_writer_counters"]
            expected_counters = {f"rtp_relay:media_observations_{key}": 0 for key in
                                 ("queue_busy", "queue_full", "queue_closed", "evi_unavailable", "evi_error")}
            expected_counters.update({"rtp_relay:media_observations_enqueued": calls,
                                      "rtp_relay:media_observations_evi_ok": calls})
            if enabled:
                if counters != expected_counters or type(ticks) is not int or ticks < 0 or not clock:
                    raise ValueError(f"Writer stats did not reconcile in {block}")
                media_cost["media_writer_cpu_usec_per_call"] = ticks * 1_000_000 / clock / calls
            elif counters is not None or ticks != 0:
                raise ValueError(f"Unexpected writer activity in the control {block}")
            media_cost["cpu_usec_per_call"] = report["cpu_usage_usec"] / calls
        results.append({
            "block": block, "profile": profile, "calls": calls, "postgres_delta": report["postgres_delta"],
            **({group_key: outcome[group_key]} if compare_evi_batch or compare_media_observations else {}),
            **media_cost,
            "sip_ladder": ladder, "pcap_sha256": generator["pcap_sha256"],
            "exit": expected_exit, "generator_failures": generator["failures"],
            "sip_establishment": establishment(pcap, per_class),
            **{key: report[key] for key in METRICS},
        })
    summary = {
        "seconds_per_class": reference[1], "cps_per_class": reference[2], "sbc_affinity": reference[3],
        **({"evi_batch": reference[4]} if not compare_evi_batch else {}),
        "blocks": results, "series_exit": series_exit,
    }
    if compare_evi_batch or compare_media_observations:
        summary.update(comparison=comparison, sipp_sha256=sipp_hash)
        group, labels = group_key, ("off", "on")
    else:
        group, labels = "profile", ("essential", "standard", "diagnostic")
    if not series_exit:
        summary["medians"] = {
            label: {key: median(row[key] for row in results if row[group] == label) for key in METRICS}
            for label in labels
        }
    if compare_media_observations and not series_exit:
        configured_cps = summary["cps_per_class"]
        tolerance = configured_cps * MEDIA_RATE_TOLERANCE
        for codec in ("pcma", "pcma_g729"):
            rates = [row["sip_establishment"][codec]["measured_cps"] for row in results]
            if max(rates) - min(rates) > tolerance or any(abs(rate - configured_cps) > tolerance for rate in rates):
                raise ValueError(f"Measured {codec} rates did not match the profile and each other: {rates}")

        def medians(label):
            group_rows = [row for row in results if row[group] == label]
            return {
                "cpu_usec_per_call": median(row["cpu_usec_per_call"] for row in group_rows),
                "media_observation_journal_bytes": median(row["media_observation_journal_bytes"] for row in group_rows),
                **{codec: {key: median(row["sip_establishment"][codec][key] for row in group_rows)
                           for key in ("p95_ms", "p99_ms")} for codec in ("pcma", "pcma_g729")},
            }

        summary["media_cost"] = {label: medians(label) for label in labels}
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--diagnostic", action="store_true",
                        help="report complete failed blocks and preserve the nonzero series status")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare-evi-batch", action="store_true",
                      help="verify mirrored A–B–B–A Standard blocks with EVI batching off and on")
    mode.add_argument("--compare-media-observations", action="store_true",
                      help="verify mirrored A–B–B–A Standard blocks with final media observations off and on")
    args = parser.parse_args()
    summary = summarize(args.evidence, diagnostic=args.diagnostic, compare_evi_batch=args.compare_evi_batch,
                        compare_media_observations=args.compare_media_observations)
    print(json.dumps(summary, indent=2))
    raise SystemExit(summary["series_exit"])
