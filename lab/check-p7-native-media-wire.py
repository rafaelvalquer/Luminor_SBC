"""Verify the native m1 boundary against the pinned lab's real delete replies."""

import argparse
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess


def verify_emission(lines, live):
    expected_rows = [line.rstrip("\n").split("|") for line in lines]
    actual_rows = [line.split("|") for line in live.read_text(encoding="ascii").splitlines()]
    actual_by_key = {tuple(row[1:5]): row for row in actual_rows}
    assert len(actual_rows) == len(actual_by_key) == len(expected_rows)
    for expected in expected_rows:
        actual = actual_by_key.pop(tuple(expected[1:5]))
        assert actual[:5] == expected[:5] and actual[7:] == expected[7:], "live m1 differs from captured NG"
        seconds, micros = map(int, actual[5:7])
        assert seconds > 0 and 0 <= micros < 1_000_000
        reference = int(expected[5]) * 1_000_000 + int(expected[6])
        assert 0 <= seconds * 1_000_000 + micros - reference < 2_000_000
    assert not actual_by_key
    print("PASS: four live m1 records match capture, with timestamps after the NG replies")


def main(encoder, evidence, output, live):
    pcap = evidence / "call.pcap"
    report = json.loads((evidence / "correlation.json").read_text())
    assert hashlib.sha256(pcap.read_bytes()).hexdigest() == report["capture_sha256"]
    assert len(report["calls"]) == 2 and report["remaining_ng_sessions"] == 0
    lines = []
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
            record = subprocess.check_output(
                [str(encoder), str(payload), key["node"], key["generation"], key["logical_call"],
                 str(attempt["attempt"]), str(micros), call["ng_id_sha256"], branch, "from_tag", "to_tag"],
                text=True, timeout=5,
            )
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
            assert record == expected_body, f"media record mismatch for NG reply frame {frame}"
            lines.append(record)
    assert len(lines) == 4
    (output / "native.m1").write_text("".join(lines), encoding="ascii")
    print("PASS: four real NG replies encoded; rejected egress absent, answered counters exact")
    if live is not None:
        verify_emission(lines, live)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encoder", type=Path)
    parser.add_argument("capture_directory", type=Path)
    parser.add_argument("output_directory", type=Path)
    parser.add_argument("--live", type=Path)
    args = parser.parse_args()
    main(args.encoder, args.capture_directory, args.output_directory, args.live)
