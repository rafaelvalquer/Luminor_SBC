"""Verify the native m1 boundary against the pinned lab's real delete replies."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main(encoder, evidence, output):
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


if __name__ == "__main__":
    binary, capture_directory, output_directory = map(Path, sys.argv[1:])
    main(binary, capture_directory, output_directory)
