"""Exercise the deployed CDR spool and scrape endpoint in the suite namespace."""

import errno
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from prometheus_ingestion import prom_query, prometheus, wait_for_query


ACK = b"CDR-SPOOL/1 ACCEPTED\n"
SERIES = 'luminor_sbc_cdr_admission_total{outcome="ack_sent"}'
JOB = 'up{job="luminor-cdr"}'
PENDING = "luminor_sbc_cdr_spool_pending_events"


def assert_observed(process, expression, value):
    rows = wait_for_query(process, expression, lambda series: len(series) == 1 and series[0]["value"][1] == str(value))
    return rows[0]["value"]


def event_packet(generation):
    event = {
        "Identity": {"Node": generation["node"], "Boot": generation["generation"], "Call": "fixture-call", "Sequence": 1},
        "Leg": "", "Attempt": 0, "Kind": "test", "CDR": {"fixture": 1},
    }
    return json.dumps(event, separators=(",", ":")).encode()


def send_event(path, generation):
    with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
        connection.settimeout(5)
        connection.connect(path)
        connection.sendall(event_packet(generation))
        assert connection.recv(32) == ACK


def wait_file(path, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return json.loads(path.read_text())
        time.sleep(.1)
    raise RuntimeError(f"CDR spool did not publish {path.name}")


def unit_identity(unit, executable=None):
    pid = int(subprocess.check_output(["systemctl", "show", unit, "-p", "MainPID", "--value"], timeout=5))
    if pid <= 1 or Path(f"/proc/{pid}/ns/net").stat().st_ino != Path("/proc/self/ns/net").stat().st_ino:
        raise RuntimeError("Service process is outside the test namespace")
    if executable is not None and not Path(f"/proc/{pid}/exe").samefile(executable):
        raise RuntimeError("Service process did not start with the fixture binary")
    status = Path(f"/proc/{pid}/status").read_text().splitlines()
    uid, gid = (int(next(line for line in status if line.startswith(f"{name}:")).split()[2])
                for name in ("Uid", "Gid"))
    groups = tuple(int(value) for value in next(line for line in status if line.startswith("Groups:")).split()[1:])
    return uid, gid, groups


def as_identity(uid, gid, groups, path, mode, *extra):
    supplementary = "--groups=" + ",".join(str(group) for group in groups) if groups else "--clear-groups"
    subprocess.run(["setpriv", f"--reuid={uid}", f"--regid={gid}", supplementary,
                    sys.executable, __file__, mode, str(path), *extra], check=True, timeout=10)


def scrape_config(prometheus_bin, work, out):
    config = work / "prometheus.json"
    config.write_text(json.dumps({
        "global": {"scrape_interval": "1s", "scrape_timeout": "800ms"},
        "scrape_configs": [{
            "job_name": "luminor-cdr", "metrics_path": "/api/v1/cdr/metrics", "follow_redirects": False,
            "authorization": {"credentials_file": str(work / "cdr-token")},
            "static_configs": [{"targets": ["127.0.0.1:8080"]}],
        }],
    }))
    subprocess.run([str(prometheus_bin / "promtool"), "check", "config", str(config)], check=True, timeout=10)
    return prometheus(prometheus_bin / "prometheus", config, work / "tsdb", out / "prometheus.log")


def exercise_journal(prometheus_bin, work, out, spool_unit, api_unit, journal):
    producer, api = unit_identity(spool_unit), unit_identity(api_unit)
    assert producer[0] != api[0] and producer[0] != 0 and api[0] != 0
    prefix = "luminor_sbc_cdr_journal_"
    record = ("fixture-node|" + "a" * 32 + "|" + "b" * 64 +
              "|opensips|0|cdr.started|1|1728000000|0|0|-|0").encode()
    with scrape_config(prometheus_bin, work, out) as process:
        initial = assert_observed(process, prefix + "replay_up", 1)
        started = float(prom_query(f"timestamp({JOB})")[0]["value"][1])
        assert_observed(process, prefix + "pending_bytes", 0)
        assert_observed(process, prefix + "last_checkpoint_timestamp_seconds", 0)
        journal.write_bytes(record)
        backlog = assert_observed(process, prefix + "pending_bytes", len(record))
        assert_observed(process, prefix + "retained_bytes", len(record))
        with journal.open("ab") as stream:
            stream.write(b"\n")
        checkpoint, = wait_for_query(process, prefix + "last_checkpoint_timestamp_seconds",
                                     lambda rows: len(rows) == 1 and int(rows[0]["value"][1]) > 0)
        drained = assert_observed(process, prefix + "pending_bytes", 0)
        assert_observed(process, prefix + "retained_bytes", len(record) + 1)
        try:
            journal.chmod(0o600)
            degraded = assert_observed(process, prefix + "replay_up", 0)
            assert_observed(process, JOB, 1)
            assert_observed(process, prefix + "pending_bytes", 0)
            assert_observed(process, prefix + "retained_bytes", 0)
            assert_observed(process, prefix + "last_checkpoint_timestamp_seconds", int(checkpoint["value"][1]))
        finally:
            journal.chmod(0o640)
        recovered = assert_observed(process, prefix + "replay_up", 1)
        assert_observed(process, prefix + "retained_bytes", len(record) + 1)
        assert_observed(process, JOB, 1)
        assert initial[0] < backlog[0] < drained[0] < degraded[0] < recovered[0]
        finished = float(prom_query(f"timestamp({JOB})")[0]["value"][1])
        series, = prom_query(f"{JOB}[1m]")
        samples = [sample for sample in series["values"] if started <= sample[0] <= finished]
        assert len(samples) >= 4 and all(sample[1] == "1" for sample in samples), samples
        assert unit_identity(spool_unit) == producer and unit_identity(api_unit) == api

    (out / "scrape.json").write_text(json.dumps({
        "initial": initial, "backlog": backlog, "drained": drained,
        "checkpoint": checkpoint["value"], "degraded": degraded, "recovered": recovered,
        "scrape_up_samples": samples,
        "producer_uid": producer[0], "api_uid": api[0],
    }, indent=2) + "\n")


def exercise_storage(prometheus_bin, work, out, spool_unit, api_unit, journal):
    producer, api = unit_identity(spool_unit), unit_identity(api_unit)
    assert producer[0] != api[0] and producer[0] != 0 and api[0] != 0
    prefix = "luminor_sbc_cdr_journal_filesystem_"
    first = os.statvfs(journal)
    assert first.f_blocks * first.f_frsize == 4 * 1024 * 1024, first
    assert first.f_files == 128, first
    available = first.f_bavail * first.f_frsize
    event_prefix = "fixture-node|" + "a" * 32 + "|" + "b" * 64 + "|opensips|0|"
    event = (event_prefix + "cdr.started|1|1728000000|0|0|-|0\n").encode()
    with scrape_config(prometheus_bin, work, out) as process:
        initial = assert_observed(process, prefix + "available_bytes", available)
        assert_observed(process, prefix + "stats_up", 1)
        assert_observed(process, prefix + "total_inodes", 128)
        assert_observed(process, prefix + "available_inodes", first.f_ffree)
        journal.write_bytes(event)
        usage = os.statvfs(journal)
        full_path = journal.with_name("pressure-fixture")
        with full_path.open("xb", buffering=0) as filler:
            remaining = usage.f_bavail * usage.f_frsize
            while remaining:
                remaining -= filler.write(b"\0" * min(remaining, 65536))
            try:
                filler.write(b"\0")
            except OSError as error:
                assert error.errno == errno.ENOSPC, error
            else:
                raise AssertionError("journal filesystem allowed another block")
        full = assert_observed(process, prefix + "available_bytes", 0)
        assert_observed(process, prefix + "stats_up", 1)
        assert_observed(process, JOB, 1)
        assert_observed(process, "luminor_sbc_cdr_journal_replay_up", 1)
        assert_observed(process, "luminor_sbc_cdr_journal_retained_bytes", len(event))
        assert journal.read_bytes() == event
        full_path.unlink()
        freed = os.statvfs(journal)
        recovered = assert_observed(process, prefix + "available_bytes", freed.f_bavail * freed.f_frsize)
        inode_fillers = []
        try:
            for index in range(freed.f_ffree):
                path = journal.with_name(f"pressure-inode-{index}")
                path.touch(exist_ok=False)
                inode_fillers.append(path)
            try:
                journal.with_name("pressure-inode-overflow").touch(exist_ok=False)
            except OSError as error:
                assert error.errno == errno.ENOSPC, error
            else:
                raise AssertionError("journal filesystem allowed another inode")
            inodes_full = assert_observed(process, prefix + "available_inodes", 0)
            assert_observed(process, prefix + "available_bytes", freed.f_bavail * freed.f_frsize)
            assert_observed(process, JOB, 1)
        finally:
            for path in inode_fillers:
                path.unlink()
        inodes_recovered = assert_observed(process, prefix + "available_inodes", freed.f_ffree)
        assert initial[0] < full[0] < recovered[0] < inodes_full[0] < inodes_recovered[0]
        assert unit_identity(spool_unit) == producer and unit_identity(api_unit) == api
        with journal.open("ab") as stream:
            stream.write((event_prefix + "cdr.answered|2|1728000000|1|200|-|0\n").encode())
        assert_observed(process, "luminor_sbc_cdr_journal_retained_bytes", journal.stat().st_size)
        assert_observed(process, "luminor_sbc_cdr_journal_pending_bytes", 0)

    (out / "scrape.json").write_text(json.dumps({
        "available_initial": initial, "available_full": full, "available_recovered": recovered,
        "observed_error": "ENOSPC", "filesystem_inodes": first.f_files,
        "inodes_full": inodes_full, "inodes_recovered": inodes_recovered,
    }, indent=2) + "\n")


def exercise_rollback(prometheus_bin, work, out, spool_unit, api_unit, journal):
    ns = Path("/proc/self/ns/net").stat().st_ino
    prefix = "luminor-cdr-lab."
    if os.geteuid() != 0 or ns == Path("/proc/1/ns/net").stat().st_ino:
        raise RuntimeError("Rollback fixture requires a disposable network namespace")
    info = work.stat()
    if (work.parent != Path("/var/lib") or not work.name.startswith(prefix)
            or work != work.resolve(strict=True) or info.st_uid != 0 or info.st_mode & 0o022):
        raise RuntimeError("Rollback fixture work directory is outside the suite")
    tag = work.name.removeprefix(prefix)
    if (len(tag) != 8 or not tag.isascii() or not tag.isalnum()
            or spool_unit != f"cdr-lab-{tag}-spool.service" or api_unit != f"cdr-lab-{tag}-api.service"):
        raise RuntimeError("Rollback requires the disposable fixture units")
    if journal != work / "evi-journal" / "events" or journal != journal.resolve(strict=True):
        raise RuntimeError("Rollback fixture journal is outside the suite")
    spool_name = spool_unit.removesuffix(".service")
    state = (Path("/var/lib") / spool_name).resolve(strict=True)
    if state not in (Path("/var/lib") / spool_name, Path("/var/lib/private") / spool_name):
        raise RuntimeError("Rollback fixture spool is outside the suite")
    checkpoint_path = state / ".evi-journal-cursor"
    producer = unit_identity(spool_unit, work / "luminor-cdr-spool")
    api = unit_identity(api_unit, work / "luminor-management-api")
    assert producer[0] != api[0] and producer[0] != 0 and api[0] != 0

    def sql(statement):
        return subprocess.check_output(
            ["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-h", "127.0.0.1", "-U", "postgres",
             "-d", "luminor_cdr_lab", "-v", "ON_ERROR_STOP=1", "-c", statement],
            text=True, timeout=5,
        ).splitlines()

    def switch(process, unit, name, version):
        active = work / name
        unit_identity(unit, active)
        subprocess.run(["systemctl", "stop", unit], check=True, timeout=35)
        assert_observed(process, JOB, 0)
        stage = active.with_suffix(".swap")
        os.link(work / f"{name}-{version}", stage)
        os.replace(stage, active)
        subprocess.run(["systemctl", "start", unit], check=True, timeout=15)
        unit_identity(unit, active)
        return assert_observed(process, JOB, 1)

    def fingerprint(path):
        info = path.stat()
        return {"device": info.st_dev, "inode": info.st_ino, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    events = "SELECT id || ':' || encode(payload, 'hex') FROM luminor.cdr_event ORDER BY id"
    event_prefix = "fixture-node|" + "a" * 32 + "|" + "b" * 64 + "|opensips|0|"
    storage_up = "luminor_sbc_cdr_journal_filesystem_stats_up"
    journal_up = "luminor_sbc_cdr_journal_replay_up"
    versions = {}
    for name in ("luminor-cdr-spool", "luminor-management-api"):
        current, previous = work / name, work / f"{name}-rollback"
        for binary in (current, previous):
            info = binary.stat()
            if (not binary.is_file() or binary != binary.resolve(strict=True)
                    or info.st_uid != 0 or info.st_mode & 0o022):
                raise RuntimeError("Unsafe rollback fixture binary")
        latest_hash, previous_hash = (fingerprint(binary)["sha256"] for binary in (current, previous))
        assert latest_hash != previous_hash
        versions[name] = {"candidate_sha256": latest_hash, "rollback_sha256": previous_hash}
        os.link(current, work / f"{name}-candidate")

    with scrape_config(prometheus_bin, work, out) as process:
        initial = assert_observed(process, storage_up, 1)
        assert sql("SELECT has_table_privilege('cdr_lab_writer', 'luminor.cdr_event', 'INSERT')") == ["f"]
        journal.write_bytes((event_prefix + "cdr.started|1|1728000000|0|0|-|0\n").encode())
        accepted = assert_observed(process, PENDING, 1)
        wait_for_query(process, "luminor_sbc_cdr_journal_last_checkpoint_timestamp_seconds",
                       lambda rows: len(rows) == 1 and int(rows[0]["value"][1]) > 0)
        record, = state.glob("*.cdr")
        durable_paths = {"journal": journal, "cursor": checkpoint_path, "record": record}
        before = {name: fingerprint(path) for name, path in durable_paths.items()}
        assert json.loads(checkpoint_path.read_text()) == {
            "Device": before["journal"]["device"], "Inode": before["journal"]["inode"],
            "Offset": journal.stat().st_size,
        }
        first = f"{record.name}:{record.read_bytes()[32:].hex()}"
        assert sql(events) == []

        spool_rolled_back = switch(process, spool_unit, "luminor-cdr-spool", "rollback")
        assert_observed(process, PENDING, 1)
        assert_observed(process, journal_up, 1)
        wait_for_query(process, storage_up, lambda rows: not rows)
        assert before == {name: fingerprint(path) for name, path in durable_paths.items()}
        assert sql(events) == []

        api_rolled_back = switch(process, api_unit, "luminor-management-api", "rollback")
        assert_observed(process, journal_up, 1)
        wait_for_query(process, storage_up, lambda rows: not rows)
        with journal.open("ab") as stream:
            stream.write((event_prefix + "cdr.answered|2|1728000001|0|200|-|0\n").encode())
        rollback_checkpoint = assert_observed(process, "luminor_sbc_cdr_journal_retained_bytes", journal.stat().st_size)
        assert_observed(process, PENDING, 2)
        carried = sorted(f"{path.name}:{path.read_bytes()[32:].hex()}" for path in state.glob("*.cdr"))
        assert len(carried) == 2 and first in carried and sql(events) == []
        assert fingerprint(record) == before["record"]
        assert json.loads(checkpoint_path.read_text()) == {
            "Device": before["journal"]["device"], "Inode": before["journal"]["inode"],
            "Offset": journal.stat().st_size,
        }
        downgraded = {name: fingerprint(path) for name, path in durable_paths.items() if name != "record"}
        sql("GRANT INSERT ON luminor.cdr_event TO cdr_lab_writer")
        replayed = assert_observed(process, PENDING, 0)
        assert sql(events) == carried
        assert list(state.glob("*.cdr")) == []

        api_restored = switch(process, api_unit, "luminor-management-api", "candidate")
        assert_observed(process, journal_up, 1)
        wait_for_query(process, storage_up, lambda rows: not rows)
        spool_restored = switch(process, spool_unit, "luminor-cdr-spool", "candidate")
        assert_observed(process, storage_up, 1)
        assert fingerprint(checkpoint_path) == downgraded["cursor"]
        assert fingerprint(journal) == downgraded["journal"]
        assert sql(events) == carried

        with journal.open("ab") as stream:
            stream.write((event_prefix + "cdr.ended|3|1728000002|0|200|-|0\n").encode())
        assert_observed(process, "luminor_sbc_cdr_journal_retained_bytes", journal.stat().st_size)
        finished = assert_observed(process, "luminor_sbc_cdr_journal_pending_bytes", 0)
        for _ in range(30):
            stored = sql(events)
            if len(stored) == 3:
                break
            time.sleep(.25)
        assert len(stored) == 3 and set(carried).issubset(stored)
        assert sql("SELECT count(*) FROM luminor.commercial_session") == ["1"]
        assert sql("SELECT producer_sequence || ':' || phase FROM luminor.cdr_milestone "
                   "ORDER BY producer_sequence") == ["1:cdr.started", "2:cdr.answered", "3:cdr.ended"]
        assert_observed(process, PENDING, 0)

    (out / "scrape.json").write_text(json.dumps({
        "versions": versions, "initial": initial, "accepted": accepted, "spool_rolled_back": spool_rolled_back,
        "api_rolled_back": api_rolled_back, "replayed": replayed, "api_restored": api_restored,
        "spool_restored": spool_restored, "finished": finished, "durable_state_before": before,
        "rollback_checkpoint": rollback_checkpoint, "durable_state_after_rollback": downgraded,
        "events_after_rollback": len(carried), "events_after_rollforward": len(stored), "commercial_sessions": 1,
    }, indent=2) + "\n")


def exercise(prometheus_bin, work, out, spool_unit, api_unit):
    admission = Path("/run") / f"{spool_unit.removesuffix('.service')}-admission"
    node = wait_file(admission / "admission.json")
    abrupt = os.environ.get("LUMINOR_LAB_CDR_ABRUPT") == "1"
    producer = unit_identity(spool_unit)
    api = unit_identity(api_unit)
    assert producer[0] != api[0] and producer[0] != 0 and api[0] != 0, (producer, api)
    assert producer[1] in api[2], (producer, api)
    as_identity(*api, admission / "events.sock", "check-private")
    with scrape_config(prometheus_bin, work, out) as process:
        initial = assert_observed(process, JOB, 1)
        assert_observed(process, SERIES, 0)
        as_identity(*producer, admission / "events.sock", "send", json.dumps(node))
        accepted = assert_observed(process, SERIES, 1)
        assert_observed(process, PENDING, 1)
        if abrupt:
            unit_identity(spool_unit)
            subprocess.run(["systemctl", "kill", "--kill-whom=main", "--signal=KILL", spool_unit],
                           check=True, timeout=5)
            offline = assert_observed(process, JOB, 0)
        else:
            try:
                subprocess.run(["systemctl", "stop", spool_unit], check=True, timeout=35)
                offline = assert_observed(process, JOB, 0)
            finally:
                subprocess.run(["systemctl", "start", spool_unit], check=True, timeout=15)
        resumed = assert_observed(process, JOB, 1)
        if abrupt:
            restarts = int(subprocess.check_output(["systemctl", "show", spool_unit, "-p",
                                                    "NRestarts", "--value"], timeout=5))
            assert restarts == 1, restarts
        assert initial[0] <= accepted[0] < offline[0] < resumed[0]
        assert wait_file(admission / "admission.json")["generation"] != node["generation"]
        assert unit_identity(api_unit) == api
        assert_observed(process, SERIES, 0)
        assert_observed(process, PENDING, 1)
        subprocess.run(["/usr/lib/postgresql/17/bin/psql", "-Xq", "-v", "ON_ERROR_STOP=1",
                        "-c", "GRANT INSERT ON luminor.cdr_event TO cdr_lab_writer"], check=True, timeout=5)
        drained = assert_observed(process, PENDING, 0)
    (out / "expected.hex").write_text(event_packet(node).hex() + "\n")
    (out / "scrape.json").write_text(json.dumps({
        "initial": initial, "accepted": accepted, "offline": offline, "resumed": resumed,
        "producer_uid": producer[0], "api_uid": api[0], "metrics_gid": producer[1],
        "drained": drained, "restart": "abrupt" if abrupt else "controlled",
    }, indent=2) + "\n")


if __name__ == "__main__":
    if sys.argv[1] == "send":
        send_event(sys.argv[2], json.loads(sys.argv[3]))
    elif sys.argv[1] == "check-private":
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as connection:
                connection.connect(sys.argv[2])
        except PermissionError:
            pass
        else:
            raise RuntimeError("The API UID reached the private admission socket")
    else:
        def terminate(signum, _frame):
            raise SystemExit(128 + signum)

        signal.signal(signal.SIGTERM, terminate)
        signal.signal(signal.SIGHUP, terminate)
        paths = tuple(Path(value) for value in sys.argv[2:5])
        if sys.argv[1] == "journal-rollback":
            exercise_rollback(*paths, *sys.argv[5:7], Path(sys.argv[7]))
        elif sys.argv[1] == "journal-storage":
            exercise_storage(*paths, *sys.argv[5:7], Path(sys.argv[7]))
        elif sys.argv[1] == "journal":
            exercise_journal(*paths, *sys.argv[5:7], Path(sys.argv[7]))
        else:
            exercise(*paths, *sys.argv[5:])
