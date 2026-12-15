"""Prepare and verify a replay of captured quality through the real journal and API."""

import argparse
import hashlib
import json
from pathlib import Path

from call_timeline_browser_fixture import ROOT, request


QUALITY_FIELDS = (
    "reporter_ssrc", "reported_source_ssrc", "samples", "jitter_ms",
    "reported_loss_percent", "mos_tenths", "round_trip_leg_us",
)


def prepare(source, destination):
    report = json.loads((source / "correlation.json").read_text())
    with (source / "call.pcap").open("rb") as capture:
        digest = hashlib.file_digest(capture, "sha256").hexdigest()
    assert digest == report["capture_sha256"] and report["remaining_ng_sessions"] == 0
    expected, rows = {}, []
    calls = report["calls"]
    assert len(calls) == 2
    originals = {}
    native = (source / "media.mixed").is_file()
    journal = source / ("media.mixed" if native else "media.m1")
    for line in journal.read_text().splitlines():
        fields = line.split("|")
        assert len(fields) == ({"m1": 21, "m2": 35} if native else {"m1": 21}).get(fields[0])
        key = tuple(fields[1:5])
        assert key not in originals
        originals[key] = fields
    for call in calls:
        node, boot, logical = (call["call"][field] for field in ("node", "generation", "logical_call"))
        assert node == "fixture-node"
        key = (node, boot, logical)
        expected[logical] = {}
        assert [attempt["attempt"] for attempt in call["attempts"]] == [1, 2]
        for attempt in call["attempts"]:
            number = attempt["attempt"]
            fields = originals.pop((*key, str(number)))
            assert fields[7] == call["ng_id_sha256"]
            quality = attempt.get("rtcp_quality", {})
            if number == 2:
                assert attempt["sip"] == 200 and quality.keys() == {"from_tag", "to_tag"}
                suffix = []
                for tag in ("from_tag", "to_tag"):
                    row = quality[tag]
                    assert row.keys() == set(QUALITY_FIELDS)
                    suffix.extend(str(row[field]) if row[field] or field != "round_trip_leg_us" else "-"
                                  for field in QUALITY_FIELDS)
                if native:
                    assert fields[0] == "m2" and fields[21:] == suffix
                else:
                    fields[0] = "m2"
                    fields.extend(suffix)
            else:
                assert attempt["sip"] == 503 and not quality and fields[0] == "m1"
            rows.append("|".join(fields))
            expected[logical][str(number)] = quality
    assert not originals
    first = calls[0]["call"]
    (destination / "identity.json").write_text(json.dumps(
        {"node": first["node"], "boot": first["generation"], "logical_call": first["logical_call"]},
    ) + "\n")
    (destination / "quality-expected.json").write_text(json.dumps(expected, sort_keys=True, indent=2) + "\n")
    # Capture routing also contains the original m1 observations. Reuse only r1;
    # the four media facts above retain their captured keys and times.
    original_routing = (source / "attempts.r1").read_text().splitlines()
    assert len(original_routing) == 4 and all(row.startswith("r1|") for row in original_routing)
    (destination / "routing").write_text("\n".join(original_routing + rows) + "\n")


def check_api(proof):
    identity = json.loads((ROOT / "identity.json").read_text())
    expected = json.loads((ROOT / "quality-expected.json").read_text())
    operator, viewer = ((ROOT / f"{role}.token").read_text() for role in ("operator", "viewer"))
    assert request("media", identity)["status"] == 401
    assert request("media", identity, viewer)["status"] == 403
    assert request("media", {**identity, "node": "other"}, operator)["status"] == 404
    results = []
    for logical_call, call in expected.items():
        response = request("media", {**identity, "logical_call": logical_call}, operator)
        assert response["status"] == 200 and response["body"]["truncated"] is False
        attempts = response["body"]["attempts"]
        assert [item["attempt"] for item in attempts] == [1, 2]
        for item in attempts:
            fields = call[str(item["attempt"])]
            actual = {}
            for direction, tag in (("ingress", "from_tag"), ("egress", "to_tag")):
                if "rtcp_quality" in item[direction]:
                    actual[tag] = item[direction]["rtcp_quality"]
            assert actual == fields, (item["attempt"], actual, fields)
        results.append(response["body"])
    (proof / "quality-api.json").write_text(json.dumps(results, indent=2) + "\n")
    print("PASS: m1 without quality, m2 measurements from capture, node/call identity and RBAC")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "api"))
    parser.add_argument("proof", type=Path)
    args = parser.parse_args()
    if args.operation == "prepare":
        prepare(args.proof / "capture", ROOT)
    else:
        check_api(args.proof)
