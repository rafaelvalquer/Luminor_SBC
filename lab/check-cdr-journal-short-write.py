"""Characterize short native journal writes in the disposable CDR suite."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def eventually(action, expected):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if action() == expected:
            return
        time.sleep(0.25)
    raise AssertionError(f"expected {expected!r}, observed {action()!r}")


def main():
    repo, work, output, journal, config = map(Path, sys.argv[1:6])
    group, engine, spool, delivery_socket = sys.argv[6:]
    ns = Path("/proc/self/ns/net").stat().st_ino
    if ns == Path("/proc/1/ns/net").stat().st_ino or journal != work / "evi-journal/events":
        raise RuntimeError("short-write fixture must use the isolated suite")
    fs = os.statvfs(journal)
    page = fs.f_frsize
    if fs.f_blocks * page != 4 * 1024 * 1024 or page < 4096:
        raise RuntimeError("short-write test requires the disposable 4 MiB filesystem")

    state = Path("/var/lib") / spool.removesuffix(".service") / ".evi-journal-cursor"
    metrics_socket = f"/run/{spool.removesuffix('.service')}-metrics/metrics.sock"

    def cursor():
        if not state.exists():
            return 0
        return json.loads(state.read_text())["Offset"]

    def metric(suffix):
        text = subprocess.check_output(
            ["curl", "-fsS", "--max-time", "2", "--unix-socket", metrics_socket, "http://localhost/metrics"],
            text=True, timeout=4,
        )
        for line in text.splitlines():
            if line.startswith(f"luminor_sbc_cdr_journal_{suffix} "):
                return int(line.rsplit(" ", 1)[1])
        raise AssertionError(f"missing journal metric {suffix}")

    def stored():
        return int(subprocess.check_output(
            ["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
             "-c", "SELECT count(*) FROM luminor.cdr_event"],
            timeout=4,
        ))

    def call(directory, profile=config):
        subprocess.run(
            ["bash", str(repo / "lab/verify-opensips-cdr-source.sh"), str(profile),
             group, str(output / directory), engine, "recover"],
            check=True, timeout=40,
        )

    # A valid, deduplicated prefix ends 64 bytes before the allocated page boundary.
    row = f"fixture-node|{'a' * 32}|{'b' * 64}|opensips|0|cdr.started|1|1728000000|0|0|-|0\n".encode()
    limit = page - 64
    copies, padding = divmod(limit, len(row))
    last = row.replace(b"|-|0\n", b"|" + b"x" * (padding + 1) + b"|0\n")
    prefix = row * (copies - 1) + last
    assert len(prefix) == limit
    journal.write_bytes(prefix)
    eventually(cursor, limit)
    eventually(stored, 1)

    filler = journal.with_name("pressure-fixture")
    try:
        with filler.open("xb", buffering=0) as stream:
            blocks = os.statvfs(journal).f_bavail
            for _ in range(blocks):
                assert stream.write(b"0" * page) == page
        assert os.statvfs(journal).f_bavail == 0
        call("calls-full")
        short = journal.read_bytes()
        assert len(short) == page and short.startswith(prefix)
        tail = short[limit:]
        assert len(tail) == 64 and b"\n" not in tail and tail.startswith(b"fixture-node|")
        assert cursor() == limit and stored() == 1
    finally:
        if filler.exists():
            filler.unlink()

    call("calls-restored")
    joined = journal.read_bytes()
    assert joined.startswith(short)
    later_rows = joined[limit:].splitlines()
    assert len(later_rows) == 5 and len(later_rows[0].split(b"|")) != 12
    assert all(len(row.split(b"|")) == 12 for row in later_rows[1:])
    eventually(lambda: metric("replay_up"), 0)
    eventually(lambda: metric("pending_bytes"), len(joined) - limit)
    assert cursor() == limit and stored() == 1
    diagnostic = subprocess.check_output(
        ["journalctl", "--no-pager", "-q", "-o", "cat", "-u", spool], text=True, timeout=5,
    )
    assert f"record_problem=malformed_record record_offset={limit}" in diagnostic, diagnostic

    # Keep the corrupt journal in place and restore delivery through the independent socket.
    assert Path(delivery_socket).is_socket()
    live = work / "opensips-evi-live.cfg"
    original = config.read_text()
    absent = f"unix:{work}/missing-evi.sock"
    assert original.count(absent) == 1
    live.write_text(original.replace(absent, f"unix:{delivery_socket}"))
    live.chmod(0o644)
    call("calls-live-evi", live)
    eventually(stored, 6)
    final = journal.read_bytes()
    assert final.startswith(joined) and len(final) > len(joined)
    eventually(lambda: metric("pending_bytes"), len(final) - limit)
    assert cursor() == limit and metric("replay_up") == 0
    (output / "cdr.json").write_text(json.dumps({
        "durable_prefix_bytes": limit, "short_write_bytes": len(tail),
        "journal_before_live_evi": len(joined), "pending_before_live_evi": len(joined) - limit,
        "journal_bytes_final": len(final), "pending_bytes_final": len(final) - limit,
        "complete_later_rows": len(later_rows) - 1, "persisted_events_via_live_evi": stored() - 1,
        "record_problem": "malformed_record", "record_offset": limit,
        "journal_sha256": hashlib.sha256(final).hexdigest(),
    }, indent=2) + "\n")
    print("PASS: native journal short write preserved prefix and paused replay", flush=True)


if __name__ == "__main__":
    main()
