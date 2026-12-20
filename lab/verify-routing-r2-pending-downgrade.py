"""Exercise a coordinated routing journal downgrade with queued and unread r2 rows.

Run inside a disposable offline Debian container with a fresh local PostgreSQL
benchmark template. The older binary must predate r2 support.
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from routing_benchmark_collector import Collector, at_eof


def wait_for(condition, label):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(.2)
    raise AssertionError(label)


def row(call, version):
    base = f"{version}|fixture-node|{'b' * 32}|{call * 64}|1|1800000000|42|pbx|legacy-1|-|direct|192.0.2.25|5061|-|-|0"
    return (base + (f"|operator-2|{'d' * 64}" if version == "r2" else "") + "\n").encode()


def append(path, data):
    with path.open("ab") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())


def snapshot(journal, state):
    paths = [journal, state / ".evi-journal-cursor", *sorted(state.glob("*.cdr"))]
    return {str(path): (path.stat().st_ino, hashlib.sha256(path.read_bytes()).hexdigest()) for path in paths}


def main(current, legacy, psql, evidence):
    assert {path.name for path in Path("/sys/class/net").iterdir()} == {"lo"}
    evidence.mkdir(exist_ok=False)
    collector = Collector(current, psql)
    collector.start_block(1)
    with tempfile.TemporaryDirectory(prefix="r2-proof-", dir="/tmp") as directory:
        root = Path(directory)
        mixed, separate = root / "mixed", root / "legacy"
        mixed.mkdir()
        separate.mkdir()
        command, journals = collector.prepare(mixed, "trace")
        route_state, route_journal = journals[1]
        credential = mixed / "database.dsn"
        valid_dsn = credential.read_text()
        # Use a missing database in the disposable cluster for the outage.
        credential.write_text(valid_dsn.replace(f"dbname={collector.database}", "dbname=unavailable_r2_fixture"))
        assert credential.read_text() != valid_dsn
        process = None

        def start(args, label):
            nonlocal process
            assert process is None
            descriptor = Path(args[args.index("--admission-socket") + 1]).parent / "admission.json"
            assert not descriptor.exists()
            with (evidence / f"{label}.log").open("wb") as log:
                process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT)
            wait_for(lambda: process.poll() is None and descriptor.is_file(), f"{label} did not start")

        def stop():
            nonlocal process
            if process is None:
                return
            process.terminate()
            try:
                assert process.wait(timeout=15) == 0
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            finally:
                process = None

        try:
            # One record may enter the queue. The second must remain in the journal.
            first, second = row("a", "r2"), row("c", "r2")
            append(route_journal, first + second)
            start(command + ["--max-events", "1"], "current-unavailable")
            cursor = route_state / ".evi-journal-cursor"
            wait_for(lambda: cursor.is_file() and json.loads(cursor.read_text())["Offset"] == len(first)
                     and len(list(route_state.glob("*.cdr"))) == 1, "r2 queue and unread suffix not preserved")
            stop()
            retained = snapshot(route_journal, route_state)
            assert collector.counts() == (0, 0, 0, 0)

            old_command, old_journals = collector.prepare(separate, "trace")
            old_command[0] = str(legacy)
            old_state, old_journal = old_journals[1]
            append(old_journal, row("e", "r1"))
            start(old_command, "legacy-separate")
            wait_for(lambda: collector.counts() == (0, 0, 1, 0) and at_eof(old_state, old_journal),
                     "legacy replay did not drain")
            stop()
            assert snapshot(route_journal, route_state) == retained

            credential.write_text(valid_dsn)
            start(command, "current-resumed")
            wait_for(lambda: collector.counts() == (0, 0, 3, 0) and at_eof(route_state, route_journal),
                     "r2 resume did not drain both records")
            stop()
            start(command, "current-restarted")
            wait_for(lambda: at_eof(route_state, route_journal), "restart did not preserve cursor")
            stop()
            facts = collector.query("SELECT logical_call, coalesce(facts->>'egress_trunk',''), "
                                    "coalesce(facts->>'profile_sha256','') FROM luminor.call_routing_attempt ORDER BY logical_call")
            expected = [f"{call * 64}|operator-2|{'d' * 64}" for call in ("a", "c")] + [f"{'e' * 64}||"]
            assert facts.splitlines() == expected
            assert route_journal.read_bytes() == first + second
            assert old_journal.read_bytes() == row("e", "r1")
            (evidence / "result.json").write_text(json.dumps({"queued_before": 1, "raw_pending_before": 1,
                "preserved_during_downgrade": True, "legacy_delivered": 1, "r2_delivered": 2,
                "final_count": collector.counts(), "facts": facts.splitlines()}, indent=2) + "\n")
        finally:
            stop()


if __name__ == "__main__":
    main(*(Path(argument).resolve(strict=index < 3) for index, argument in enumerate(sys.argv[1:])))
