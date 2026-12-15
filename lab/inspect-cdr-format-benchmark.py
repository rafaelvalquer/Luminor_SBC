"""Verify and summarize the mixed CDR journal A/B/B/A benchmark."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
from statistics import median


BLOCKS = (("a1", "v1"), ("b1", "v2"), ("b2", "v2"), ("a2", "v1"))
V2_MARKER = b"# luminor-requires: cdr-journal-frame-v2\n"
V2_EMITTER = (
    b'    $var(cdr_frame_sum) = $(avp(cdr_row){s.sha256});\n'
    b'    pv_printf($avp(cdr_frame), "@LUMINOR-CDR/2@|$var(cdr_frame_sum)|$avp(cdr_row)|@END!");\n'
    b'    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_frame));\n'
    b'    $avp(cdr_frame) := NULL;\n'
)
V1_EMITTER = b'    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_row));\n'
METRICS = (
    "cpu_usage_usec", "cpu_throttled_usec", "peak_memory_bytes", "peak_sessions",
    "cdr_events_while_media_active", "evi_backpressure_reports",
    "cdr_journal_bytes", "routing_journal_bytes", "postgres_wal_bytes",
)


def checked_bytes(path, expected_digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError(f"Hash mismatch for {path}")
    return data


def summarize(root):
    exits = json.loads((root / "block-exits.json").read_text(encoding="utf-8-sig"))
    expected = [dict(block=block, format=fmt, generator=0, sbc=0) for block, fmt in BLOCKS]
    if exits != expected:
        raise ValueError("Expected four successful A/B/B/A blocks")
    establishment = runpy.run_path(str(Path(__file__).with_name("inspect-routing-benchmark-native.py")))["establishment"]
    results = []
    reference = None
    for block, fmt in BLOCKS:
        case = root / block
        report = json.loads((case / "result.json").read_text(encoding="utf-8"))
        config = checked_bytes(case / "opensips.cfg", report["opensips_config_sha256"])
        profile = json.loads(checked_bytes(case / "trunks.json", report["profile_sha256"]))
        if report["cdr_format"] != fmt or profile["observability"].pop("cdr_journal_format") != fmt:
            raise ValueError(f"Unexpected journal format in {block}")
        if fmt == "v2":
            if config.count(V2_MARKER) != 1 or config.count(V2_EMITTER) != 1:
                raise ValueError(f"Unexpected v2 emitter in {block}")
            config = config.replace(V2_MARKER, b"", 1).replace(V2_EMITTER, V1_EMITTER, 1)
        if config.count(V1_EMITTER) != 1 or V2_MARKER in config:
            raise ValueError(f"Unexpected normalized emitter in {block}")
        config = config.replace(f"/bench-state/{block}/".encode(), b"/bench-state/BLOCK/")
        conditions = (config, profile, *(report[key] for key in (
            "seconds_per_class", "calls_per_second_per_class", "affinity",
            "sha256", "evi_batch", "media_session_sampler", "link",
        )))
        if reference is None:
            reference = conditions
        if conditions != reference:
            raise ValueError(f"Benchmark conditions differ in {block}")
        calls_per_class = report["seconds_per_class"] * report["calls_per_second_per_class"]
        calls = 2 * calls_per_class
        if report["postgres_delta"] != [5 * calls, calls, calls, 0] or report["media_sessions_remaining"]:
            raise ValueError(f"Unexpected projection counts or remaining media in {block}")
        if not 0 < report["cdr_events_while_media_active"] <= 5 * calls:
            raise ValueError(f"No valid projection sample with active media in {block}")
        generator = report["generator"]
        if generator["failures"]:
            raise ValueError(f"Generator validation failed in {block}")
        pcap = case / "generator/mixed.pcap"
        with pcap.open("rb") as capture:
            if hashlib.file_digest(capture, "sha256").hexdigest() != generator["pcap_sha256"]:
                raise ValueError(f"PCAP hash mismatch in {block}")
        results.append({
            "block": block, "format": fmt, "calls": calls, "cdr": calls * 5,
            "pcap_sha256": generator["pcap_sha256"],
            "sip_establishment": establishment(pcap, calls_per_class),
            **{key: report[key] for key in METRICS},
        })
    medians = {
        fmt: {key: median(row[key] for row in results if row["format"] == fmt) for key in METRICS}
        for fmt in ("v1", "v2")
    }
    return {
        "seconds_per_class": reference[2], "cps_per_class": reference[3],
        "sbc_affinity": reference[4], "evi_batch": reference[6],
        "blocks": results, "medians": medians,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    print(json.dumps(summarize(parser.parse_args().evidence), indent=2))
