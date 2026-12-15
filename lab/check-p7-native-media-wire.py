"""Verify native observations against the pinned lab's real delete replies."""

import argparse
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import runpy


def verify_emission(lines, live):
    expected_rows = [line.rstrip("\n").split("|") for line in lines]
    actual_rows = [line.split("|") for line in live.read_text(encoding="ascii").splitlines()]
    actual_by_key = {tuple(row[1:5]): row for row in actual_rows}
    assert len(actual_rows) == len(actual_by_key) == len(expected_rows)
    for expected in expected_rows:
        actual = actual_by_key.pop(tuple(expected[1:5]))
        assert actual[:5] == expected[:5] and actual[7:] == expected[7:], "live media observation differs from captured NG"
        seconds, micros = map(int, actual[5:7])
        assert seconds > 0 and 0 <= micros < 1_000_000
        reference = int(expected[5]) * 1_000_000 + int(expected[6])
        assert 0 <= seconds * 1_000_000 + micros - reference < 2_000_000
    assert not actual_by_key
    print("PASS: four live media records match capture, with timestamps after the NG replies")


def main(encoder, evidence, output, live, quality=False):
    pcap = evidence / "call.pcap"
    report = json.loads((evidence / "correlation.json").read_text())
    assert hashlib.sha256(pcap.read_bytes()).hexdigest() == report["capture_sha256"]
    assert len(report["calls"]) == 2 and report["remaining_ng_sessions"] == 0
    lines = []
    quality_count = 0
    switched_count = 0
    for call in report["calls"]:
        key = call["call"]
        for attempt in call["attempts"]:
            frame = int(attempt["ng_delete_reply_frame"])
            wire = subprocess.check_output(
                ["tshark", "-nr", str(pcap), "-Y", f"frame.number == {frame} && udp.srcport == 2223",
                 "-T", "fields", "-e", "frame.time_epoch", "-e", "udp.payload"],
                text=True, timeout=8,
            ).strip()
            when, raw = wire.split("\t")
            cookie, sep, body = bytes.fromhex(raw).partition(b" ")
            assert cookie and sep and body.startswith(b"d")
            payload = output / f"delete-{frame}.bencode"
            payload.write_bytes(body)
            micros = int(Decimal(when) * 1_000_000)
            sec, usec = divmod(micros, 1_000_000)
            branch = attempt.get("ng_branch", "-")
            args = [str(encoder), str(payload), key["node"], key["generation"], key["logical_call"],
                    str(attempt["attempt"]), str(micros), call["ng_id_sha256"], branch, "from_tag", "to_tag"]
            record = subprocess.check_output(args + (["quality"] if quality else []), text=True, timeout=5)
            if attempt["sip"] == 503:
                # In each rejected attempt only the ingress has an explicit tag.
                counts = ["0"] * 6 + ["-"] * 6
            else:
                assert attempt["sip"] == 200
                counts = []
                for tag in ("from_tag", "to_tag"):
                    for flow in ("RTP", "RTCP"):
                        counters = attempt["legs"][tag]["streams"][flow]
                        counts.extend((str(counters["packets"]), str(counters["bytes"]), "0"))
            expected_body = "|".join(["m1", key["node"], key["generation"], key["logical_call"],
                str(attempt["attempt"]), str(sec), str(usec), call["ng_id_sha256"], branch, *counts]) + "\n"
            if quality and attempt["sip"] == 200:
                quality_count += 1
                if "rtcp_source_switch" in attempt:
                    assert sorted(attempt["rtcp_source_switch"].values()) == [1, 1, 2]
                    switched_count += 1
                else:
                    readings = attempt["rtcp_quality"]
                    assert set(readings) == {"from_tag", "to_tag"}
                    expected_m1 = expected_body
                    expected_body = append_quality(expected_m1, readings)
                    check_quality_controls(args, body, output, expected_m1, readings)
            assert record == expected_body, f"media record mismatch for NG reply frame {frame}"
            lines.append(record)
    assert len(lines) == 4
    assert quality_count == (2 if quality else 0) and switched_count <= 1
    (output / ("native.mixed" if quality else "native.m1")).write_text("".join(lines), encoding="ascii")
    print("PASS: four real NG replies encoded; rejected egress absent, answered counters exact")
    if live is not None:
        verify_emission(lines, live)


def append_quality(baseline, readings):
    fields = baseline.rstrip("\n").split("|")
    fields[0] = "m2"
    for tag in ("from_tag", "to_tag"):
        if tag not in readings:
            fields += ["-"] * 7
            continue
        row = readings[tag]
        fields.extend(str(row[field]) for field in (
            "reporter_ssrc", "reported_source_ssrc", "samples", "jitter_ms",
            "reported_loss_percent", "mos_tenths",
        ))
        fields.append(str(row["round_trip_leg_us"]) if row["round_trip_leg_us"] else "-")
    return "|".join(fields) + "\n"


def bencode(value):
    if isinstance(value, int):
        return f"i{value}e".encode()
    if isinstance(value, str):
        data = value.encode()
        return str(len(data)).encode() + b":" + data
    if isinstance(value, list):
        return b"l" + b"".join(map(bencode, value)) + b"e"
    return b"d" + b"".join(bencode(key) + bencode(value[key]) for key in sorted(value)) + b"e"


def check_quality_controls(args, body, output, expected_m1, readings):
    decode = runpy.run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))["decode"]
    snapshot = decode(body)
    # This is independent of NG module configuration and tests the C boundary.
    assert subprocess.check_output(args, text=True, timeout=5) == expected_m1
    trial = output / "quality-control.bencode"

    def run(reply, expected):
        trial.write_bytes(bencode(reply))
        assert subprocess.check_output([args[0], str(trial), *args[2:], "quality"], text=True, timeout=5) == expected

    first = str(readings["from_tag"]["reporter_ssrc"])
    second = str(readings["to_tag"]["reporter_ssrc"])
    sample = deepcopy(snapshot)
    del sample["SSRC"][second]
    sample["SSRC"][first]["average MOS"]["round-trip time leg"] = 0
    sample["SSRC"][first]["average MOS"]["jitter"] = 0
    sample["SSRC"][first]["average MOS"]["packet loss"] = 0
    run(sample, append_quality(expected_m1, {"from_tag": {
        **readings["from_tag"], "round_trip_leg_us": 0, "jitter_ms": 0, "reported_loss_percent": 0,
    }}))

    sample = deepcopy(snapshot)
    first_stream, = [stream for stream in sample["tags"]["from_tag"]["medias"][0]["streams"]
                     if "RTP" in stream["flags"]]
    first_stream["ingress SSRCs"].append({"SSRC": 0x76543210})
    run(sample, expected_m1)

    sample = deepcopy(snapshot)
    sample["SSRC"][first]["average MOS"]["samples"] = 1000
    run(sample, expected_m1)

    sample = deepcopy(snapshot)
    sample["SSRC"]["0" + first] = sample["SSRC"].pop(first)
    run(sample, expected_m1)

    sample = deepcopy(snapshot)
    first_stream, = [stream for stream in sample["tags"]["from_tag"]["medias"][0]["streams"]
                     if "RTP" in stream["flags"]]
    first_stream["egress SSRCs"][0]["SSRC"] = 0x76543210
    run(sample, expected_m1)
    sample = deepcopy(snapshot)
    average = sample["SSRC"][first]["average MOS"]
    average.update({f"x{i}": "" for i in range(4100)})
    run(sample, expected_m1)

    # Build a duplicate root key on the wire, which a Python dictionary cannot represent.
    trial.write_bytes(b"d4:SSRCde" + body[1:])
    assert subprocess.check_output([args[0], str(trial), *args[2:], "quality"], text=True, timeout=5) == expected_m1
    trial.unlink()
    print("PASS: flag off, one-sided/zero quality, multiple SSRCs, limits, budget, duplicates and wrong source")


def verify_source_switch(encoder, evidence, output):
    rtcp = runpy.run_path(str(Path(__file__).with_name("check-p7-rtcp-quality.py")))
    digest = hashlib.sha256(b"p7-rtcp-source-switch").hexdigest()
    for mode in ("cq", "lq"):
        result = json.loads((evidence / f"{mode}.json").read_text(encoding="utf-8"))
        rtcp["validate_capture"](result, evidence / f"{mode}.pcap")
        rtcp["validate_source_switch"](result, mode)

        # The captured direct NG fixture uses JSON. Re-encode the verified
        # snapshot to exercise the producer's Bencode parser.
        payload = output / f"source-switch-{mode}.bencode"
        payload.write_bytes(bencode(result["source-switch"]["delete"]))
        command = [str(encoder), str(payload), "fixture-node", "1" * 32, "2" * 64,
                   "1", "1000000", digest, "-", *rtcp["TAGS"]]
        baseline = subprocess.check_output(command, text=True, timeout=5)
        enabled = subprocess.check_output([*command, "quality"], text=True, timeout=5)
        assert enabled == baseline, f"{mode}: ambiguous SSRCs altered the observation"
        fields = baseline.rstrip("\n").split("|")
        assert fields[0] == "m1" and len(fields) == 21 and fields[7] == digest
        assert tuple(map(int, fields[9:])) == (16, 2752, 0, 4, 120, 0) * 2
        (output / f"source-switch-{mode}.m1").write_text(baseline, encoding="ascii")
        print(f"PASS: {mode} source switch preserves both legs' counters in m1")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encoder", type=Path)
    parser.add_argument("capture_directory", type=Path)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--live", type=Path)
    parser.add_argument("--quality", action="store_true")
    parser.add_argument("--source-switch", type=Path, help="also replay the verified CQ and LQ source-switch captures")
    args = parser.parse_args()
    main(args.encoder, args.capture_directory, args.output_directory, args.live, args.quality)
    if args.source_switch:
        verify_source_switch(args.encoder, args.source_switch, args.output_directory)
