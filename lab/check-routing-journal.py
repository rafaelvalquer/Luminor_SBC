"""Validate Routing Trace isolation and coordinated journal rotation in the disposable CDR suite."""

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import time

from prometheus_ingestion import prometheus, wait_for_query


PREFIX = "luminor_sbc_routing_trace_journal_"
DELIVERY_PREFIX = "luminor_sbc_routing_trace_"
JOBS = {"routing": "/api/v1/cdr/routing/metrics", "cdr": "/api/v1/cdr/metrics"}
COUNTS = """
SELECT (SELECT count(*) FROM luminor.cdr_event),
       (SELECT count(*) FROM luminor.commercial_session),
       (SELECT count(*) FROM luminor.call_routing_attempt)
"""


def sample(process, metric, matches):
    rows = wait_for_query(process, metric, lambda rows: len(rows) == 1 and matches(int(rows[0]["value"][1])))
    return int(rows[0]["value"][1])


def assert_scrapes(process):
    expected = {job: "1" for job in JOBS}
    return wait_for_query(process, "up", lambda rows: {
        row["metric"]["job"]: row["value"][1] for row in rows
    } == expected)


def assert_continuous_scrapes(process, fault_started):
    def ready(rows):
        return {row["metric"]["job"] for row in rows} == JOBS.keys() and all(
            sum(stamp >= fault_started for stamp, _ in row["values"]) >= 3 for row in rows
        )

    rows = wait_for_query(process, "up[60s]", ready)
    samples = {row["metric"]["job"]: [value for stamp, value in row["values"] if stamp >= fault_started]
               for row in rows}
    assert all(set(values) == {"1"} for values in samples.values()), samples
    return samples


def systemctl(action, unit):
    subprocess.run(["systemctl", action, unit], check=True, timeout=15)


def wait_for_counts(expected):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        result = subprocess.check_output(
            ["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-c", COUNTS], text=True, timeout=2
        )
        actual = tuple(map(int, result.strip().split("|")))
        if actual == expected:
            return
        time.sleep(.25)
    raise RuntimeError(f"CDR, session and Routing Trace counts: got {actual}, expected {expected}")


def check_rotation(process, unit, journal):
    sealed = journal.with_suffix(".sealed")
    original = journal.read_bytes()
    successor = original.splitlines(keepends=True)[-1]
    assert successor.endswith(b"\n") and len(successor) < len(original)
    systemctl("stop", unit)
    assert not sealed.exists()
    journal.rename(sealed)
    metadata = sealed.stat()
    with journal.open("xb") as active:
        os.fchown(active.fileno(), metadata.st_uid, metadata.st_gid)
        os.fchmod(active.fileno(), 0o640)
        active.write(successor)
        active.flush()
        os.fsync(active.fileno())
    systemctl("start", unit)
    retained = sample(process, PREFIX + "retained_bytes", lambda n: n == len(original) + len(successor))
    sample(process, PREFIX + "pending_bytes", lambda n: n == 0)
    sample(process, PREFIX + "replay_up", lambda n: n == 1)
    cursor = Path("/var/lib", unit.removesuffix(".service") + "-routing", ".evi-journal-cursor")
    stat = journal.stat()
    position = json.loads(cursor.read_text())
    assert (position["Device"], position["Inode"], position["Offset"]) == (stat.st_dev, stat.st_ino, stat.st_size)
    sample(process, DELIVERY_PREFIX + "spool_pending_events", lambda n: n == 0)
    sample(process, DELIVERY_PREFIX + "delivery_replay_up", lambda n: n == 1)
    sample(process, DELIVERY_PREFIX + "delivery_failed_passes_total", lambda n: n == 0)
    systemctl("stop", unit)
    # The lab preserves a verified copy before removing the sealed segment.
    archive = journal.parent.parent / "routing-sealed.archive"
    with archive.open("xb") as output:
        output.write(sealed.read_bytes())
        output.flush()
        os.fsync(output.fileno())
    assert archive.read_bytes() == original
    sealed.unlink()
    systemctl("start", unit)
    remaining = sample(process, PREFIX + "retained_bytes", lambda n: n == len(successor))
    sample(process, PREFIX + "replay_up", lambda n: n == 1)
    assert_scrapes(process)
    return {"retained_with_sealed_bytes": retained, "retained_after_archive_bytes": remaining}


def check_live_rotation(process, work, out, unit, journal, cdr, group, engine):
    mi = work / "live-rotation-mi"
    mi.mkdir(mode=0o700)
    os.chown(mi, pwd.getpwnam("opensips").pw_uid, journal.stat().st_gid)
    config = work / "opensips-live-rotation.cfg"
    original = (work / "opensips-evi.cfg").read_text()
    loader = 'loadmodule "tm.so"'
    assert original.count(loader) == 1 and original.count("udp_workers=2") == 1
    # Pin the trace to a worker that already opened the predecessor. Another
    # worker could open the successor on its first event, before the MI call.
    original = original.replace("udp_workers=2", "udp_workers=1", 1)
    config.write_text(original.replace(loader, loader + '\nloadmodule "mi_datagram.so"\n'
                                      f'modparam("mi_datagram", "socket_name", "{mi}/server.sock")\n'
                                      'modparam("mi_datagram", "unix_socket_mode", 0600)', 1))
    config.chmod(0o644)
    invocation = subprocess.check_output(["systemctl", "show", "-p", "InvocationID", "--value", unit],
                                         text=True, timeout=5).strip()
    assert invocation
    verifier = Path(__file__).with_name("verify-opensips-cdr-source.sh")
    output = out / "live-rotation"
    subprocess.run(["timeout", "--kill-after=5s", "130s", "bash", str(verifier), str(config), group,
                    str(output), engine, "routing-live-rotation", unit, str(journal), str(cdr), str(mi / "server.sock")],
                   check=True)
    report = json.loads((output / "rotation.json").read_text())
    report["scrapes_during_rotation"] = assert_continuous_scrapes(process, report["exchange_started_at"])
    sample(process, PREFIX + "pending_bytes", lambda n: n == 0)
    sample(process, PREFIX + "replay_up", lambda n: n == 1)
    retained = report.get("live_retained_bytes", report["predecessor_bytes"] + report["successor_bytes"])
    sample(process, PREFIX + "retained_bytes", lambda n: n == retained)
    assert invocation == subprocess.check_output(["systemctl", "show", "-p", "InvocationID", "--value", unit],
                                                 text=True, timeout=5).strip()
    return report


def main(binaries, work, out, unit, journal, cdr, group, engine):
    assert re.fullmatch(r"cdr-lab-[A-Za-z0-9]{8}-spool\.service", unit)
    assert journal == work / "routing-journal/events" and cdr == work / "evi-journal/events"
    mode = os.environ.get("LUMINOR_LAB_ROUTING_OPERATIONS")
    disk_mode = mode in ("recover", "retain", "expire")
    assert (journal.stat().st_dev != cdr.stat().st_dev) == (not disk_mode)
    assert 0 < journal.stat().st_size < 4 * 1024 * 1024
    connection = HTTPConnection("127.0.0.1", 8080, timeout=2)
    try:
        connection.request("GET", JOBS["routing"])
        assert connection.getresponse().status == 401
    finally:
        connection.close()
    config = work / "routing-prometheus.json"
    config.write_text(json.dumps({"global": {"scrape_interval": "1s", "scrape_timeout": "750ms"},
        "scrape_configs": [
            {"job_name": name, "metrics_path": path, "follow_redirects": False,
             "authorization": {"credentials_file": str(work / "cdr-token")},
             "static_configs": [{"targets": ["127.0.0.1:8080"]}]}
            for name, path in JOBS.items()]}))
    subprocess.run([str(binaries / "promtool"), "check", "config", str(config)], check=True, timeout=10)
    with prometheus(binaries / "prometheus", config, work / "routing-tsdb", out / "routing-prometheus.log") as process:
        assert_scrapes(process)
        sample(process, PREFIX + "replay_up", lambda n: n == 1)
        wait_for_counts((7, 1, 2))
        start = sample(process, PREFIX + "blocked_passes_total", lambda n: n >= 0)
        initial_cdr = cdr.read_bytes()
        journal_length = journal.stat().st_size
        initial_mode = journal.stat().st_mode & 0o777
        # Keep the OpenSIPS owner able to append. The reader rejects the journal
        # while its metadata differs from the expected owner/group access mode.
        journal.chmod(0o600)
        fault_started = time.time()
        try:
            sample(process, PREFIX + "replay_up", lambda n: n == 0)
            blocked = sample(process, PREFIX + "blocked_passes_total", lambda n: n > start)
            verifier = Path(__file__).with_name("verify-opensips-cdr-source.sh")
            subprocess.run(["timeout", "--kill-after=5s", "45s", "bash", str(verifier),
                            str(work / "opensips-evi.cfg"), group, str(out / "calls-during-routing-fault"),
                            engine, "failover"], check=True)
            wait_for_counts((14, 2, 2))
            assert journal.stat().st_size > journal_length
            commercial_during_fault = cdr.read_bytes()
            assert commercial_during_fault.startswith(initial_cdr) and len(commercial_during_fault) > len(initial_cdr)
            scrape_samples = assert_continuous_scrapes(process, fault_started)
            sample(process, "luminor_sbc_cdr_journal_replay_up", lambda n: n == 1)
        finally:
            journal.chmod(initial_mode)
        sample(process, PREFIX + "replay_up", lambda n: n == 1)
        sample(process, PREFIX + "pending_bytes", lambda n: n == 0)
        wait_for_counts((14, 2, 4))
        if mode in ("live", "recover", "retain", "expire"):
            result = check_live_rotation(process, work, out, unit, journal, cdr, group, engine)
            wait_for_counts(tuple(result["counts"]))
            assert cdr.read_bytes().startswith(commercial_during_fault)
        else:
            result = check_rotation(process, unit, journal)
            wait_for_counts((14, 2, 4))
            assert cdr.read_bytes() == commercial_during_fault
    result.update(blocked_passes=blocked - start, scrape_samples_during_journal_failure=scrape_samples,
                  commercial_journal_bytes_before=len(initial_cdr),
                  commercial_journal_bytes_after=len(commercial_during_fault),
                  commercial_events_during_fault=14, commercial_sessions_during_fault=2,
                  routing_attempts_during_fault=2, routing_attempts_after_recovery=4,
                  isolated_filesystem=not disk_mode, unauthorized_status=401)
    (out / "routing-journal-scrape.json").write_text(json.dumps(result, indent=2) + "\n")
    print("PASS: authenticated Prometheus scrapes during isolated Routing Trace failure, recovery and rotation")


if __name__ == "__main__":
    binaries, work, out, unit, journal, cdr, group, engine = sys.argv[1:]
    main(Path(binaries), Path(work), Path(out), unit, Path(journal), Path(cdr), group, engine)
