"""Check the live SIP Ladder collector in the isolated CLI VM fixture."""

import json
from pathlib import Path
import selectors
import socket
import struct
import subprocess
import sys
import time

UNIT = "luminor-sbc-sip-trace.service"
CHECK = "sip-ladder-counters"
MARKER = "fixture-ladder-private"
TRACE_ID = "b" * 64
CORRELATION = "fixture-ladder:" + "a" * 32 + ":" + TRACE_ID


def systemd_value(property_name):
    return subprocess.check_output(
        ["systemctl", "show", "--value", "-p", property_name, UNIT], text=True, timeout=5
    ).strip()


def wait_samples(invocation, count):
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline:
        journal = subprocess.run(
            ["journalctl", "--quiet", "--no-pager", "--boot=0", "--output=json", "--output-fields=MESSAGE",
             "--lines=2", "--grep=INFO SIP trace collector counters ", "_SYSTEMD_UNIT=" + UNIT,
             "_SYSTEMD_INVOCATION_ID=" + invocation],
            text=True, capture_output=True, timeout=5,
        )
        if journal.returncode == 0 and len(journal.stdout.splitlines()) >= count:
            return
        time.sleep(0.5)
    raise AssertionError(f"SIP Ladder did not emit {count} samples")


def doctor(ctl, requested=True):
    argv = [ctl, "--json", "doctor"]
    if requested:
        argv.append("--sip-ladder-counters")
    run = subprocess.run(argv, text=True, capture_output=True, timeout=10)
    assert run.returncode in (0, 1), run.returncode
    assert MARKER not in run.stdout + run.stderr and TRACE_ID not in run.stdout + run.stderr
    assert "INFO SIP trace collector counters" not in run.stdout + run.stderr
    checks = {item["id"]: item for item in json.loads(run.stdout)["checks"]}
    return checks.get(CHECK)


def packet(sequence):
    timestamp = time.time()
    payload = (
        f"INVITE sip:{MARKER}@example.invalid SIP/2.0\r\n"
        f"Via: SIP/2.0/UDP 192.0.2.10:5060;branch=z9hG4bKfixture{sequence}\r\n"
        "From: <sip:sender@example.invalid>;tag=fixture-tag\r\n"
        "To: <sip:receiver@example.invalid>\r\n"
        f"Call-ID: {MARKER}\r\nCSeq: {sequence} INVITE\r\nContent-Length: 0\r\n\r\n"
    ).encode()
    chunks = {
        1: b"\x02", 2: b"\x11", 3: socket.inet_aton("192.0.2.10"), 4: socket.inet_aton("192.0.2.20"),
        7: struct.pack("!H", 5060), 8: struct.pack("!H", 5060),
        9: struct.pack("!I", int(timestamp)), 10: struct.pack("!I", 1000), 11: b"\x01",
        15: payload, 17: CORRELATION.encode(),
    }
    content = b"".join(struct.pack("!HHH", 0, kind, len(value) + 6) + value for kind, value in chunks.items())
    return b"HEP3" + struct.pack("!H", len(content) + 6) + content


def exercise_pressure():
    # Hold one harmless fixture write in the worker while its one-slot queue fills.
    with subprocess.Popen(
        ["psql", "-XAtq", "-v", "ON_ERROR_STOP=1"], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    ) as db, selectors.DefaultSelector() as ready:
        try:
            db.stdin.write("BEGIN;\nLOCK TABLE luminor.sip_trace IN ACCESS EXCLUSIVE MODE;\nSELECT 'fixture-lock';\n")
            db.stdin.flush()
            ready.register(db.stdout, selectors.EVENT_READ)
            assert ready.select(5) and db.stdout.readline().strip() == "fixture-lock"
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as hep:
                hep.bind(("127.0.0.1", 9061))
                for sequence in range(1, 9):
                    hep.sendto(packet(sequence), ("127.0.0.1", 9060))
            time.sleep(0.25)
            db.stdin.write("COMMIT;\n\\q\n")
            db.stdin.flush()
            assert db.wait(timeout=5) == 0
        finally:
            if db.poll() is None:
                db.terminate()
                db.wait(timeout=5)


def main():
    assert Path("/etc/luminor-cli-vm-fixture").read_text().strip() == "luminor-cli-v2"
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert len(subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()) == 1
    assert not subprocess.check_output(["ip", "-4", "route", "show", "default"])
    assert not subprocess.check_output(["ip", "-6", "route", "show", "default"])
    ctl = sys.argv[1]
    assert doctor(ctl, False) is None
    invocation = systemd_value("InvocationID")
    wait_samples(invocation, 1)
    baseline = doctor(ctl)
    assert baseline["result"] == "UNKNOWN" and baseline["evidence"]["totals"]["stored"] == 0, baseline
    exercise_pressure()
    wait_samples(invocation, 2)
    snapshot = doctor(ctl)
    assert snapshot["result"] == "WARN", snapshot
    delta = snapshot["evidence"]["delta"]
    assert delta["queue_full"] > 0 and delta["stored"] > 0, delta
    rows = subprocess.check_output(
        ["psql", "-XAtq", "-v", "ON_ERROR_STOP=1", "-c",
         "SELECT count(*) FROM luminor.sip_trace_message WHERE trace_id = '" + TRACE_ID + "'"],
        text=True, timeout=5,
    )
    assert int(rows.strip()) == delta["stored"], (rows, delta)
    subprocess.run(["systemctl", "restart", UNIT], check=True, timeout=15)
    assert systemd_value("InvocationID") != invocation
    restarted = doctor(ctl)
    assert restarted["result"] == "UNKNOWN" and restarted["evidence"] is None, restarted
    print(f"PASS SIP Ladder: {delta['stored']} metadados persistidos, {delta['queue_full']} descartes, reinício isolado", flush=True)


if __name__ == "__main__":
    main()
