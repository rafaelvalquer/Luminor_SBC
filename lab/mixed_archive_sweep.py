"""Synthetic archives for the private mixed-media benchmark."""

import hashlib
import json
from pathlib import Path
import runpy
import sys
import time


INSTALLER = Path(__file__).resolve().parents[1] / "installer"
STREAMS = {"cdr": ".cdr", "routing": ".r1"}
PAYLOADS = 128
RECEIPTS = 64
SIZE = 32 * 1024
MAX_AGE_SECONDS = 3600


def prepare(root):
    root.mkdir(mode=0o700)
    marker = root / "synthetic-archive-fixture"
    marker.touch(mode=0o600)
    (root / "journals").mkdir(mode=0o700)
    for stream, suffix in STREAMS.items():
        archive = root / stream
        archive.mkdir(mode=0o700)
        for number in range(1, PAYLOADS + RECEIPTS + 1):
            key = f"{number:032x}"
            data = hashlib.shake_256(f"fixture-{stream}-{key}".encode()).digest(SIZE)
            receipt = {"rotation": {"id": key}, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                       "archived_at_ns": 1, "payload_suffix": suffix}
            if number <= PAYLOADS:
                filename = archive / (key + suffix)
                filename.write_bytes(data)
                filename.chmod(0o600)
                metadata = archive / (key + ".json")
            else:
                receipt["expired_at_ns"] = 2
                metadata = archive / (key + ".expired.json")
            metadata.write_text(json.dumps(receipt))
            metadata.chmod(0o600)


def sweep(root):
    if root.name != "archive-sweep-fixture" or root.resolve(strict=True) != root:
        raise RuntimeError("archive benchmark requires a fresh synthetic fixture")
    if not (root / "synthetic-archive-fixture").is_file():
        raise RuntimeError("synthetic archive fixture marker is missing")
    maintenance = runpy.run_path(str(INSTALLER / "journal-maintenance.py"))
    rotation, rename = maintenance["rotation"], maintenance["rename"]
    result = {}
    for stream, suffix in STREAMS.items():
        start_ns = time.time_ns()
        start_cpu_ns = time.process_time_ns()
        counts = rotation.sweep_retention(root / "journals" / f"{stream}.log", root / stream, MAX_AGE_SECONDS,
                                          rename, receipt_max_age_seconds=MAX_AGE_SECONDS, payload_suffix=suffix)
        cpu_ns = time.process_time_ns() - start_cpu_ns
        end_ns = time.time_ns()
        expected_payloads = [f"{number:032x}" for number in range(1, PAYLOADS + 1)]
        expected_receipts = [f"{number:032x}" for number in range(PAYLOADS + 1, PAYLOADS + RECEIPTS + 1)]
        if counts["expired"] != expected_payloads or counts["purged_receipts"] != expected_receipts:
            raise RuntimeError(f"unexpected synthetic archive sweep outcome: {stream}")
        result[stream] = {"start_ns": start_ns, "end_ns": end_ns, "cpu_ns": cpu_ns,
                          "expired": len(counts["expired"]), "purged_receipts": len(counts["purged_receipts"])}
    return result


if __name__ == "__main__":
    print(json.dumps(sweep(Path(sys.argv[1]))))
