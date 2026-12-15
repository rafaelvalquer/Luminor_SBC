"""Prove an OpenSIPS writer handoff in the disposable Routing Trace suite."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import socket
import stat
import struct
import subprocess
import sys
import time

from prometheus_ingestion import prom_query


def descendants(root):
    actors = {}
    pending = [root]
    while pending:
        pid = pending.pop()
        process = Path("/proc", str(pid))
        try:
            started = process.joinpath("stat").read_text().rsplit(")", 1)[1].split()[19]
            children = process.joinpath("task", str(pid), "children").read_text()
        except FileNotFoundError:
            continue
        actors[pid] = started
        pending.extend(map(int, children.split()))
    return actors


def no_open_inode(actors, identity):
    for pid in actors:
        for descriptor in Path("/proc", str(pid), "fd").iterdir():
            try:
                info = descriptor.stat()
            except FileNotFoundError:
                continue
            if (info.st_dev, info.st_ino) == identity:
                return False
    return True


def verify_attempts(predecessor, successor):
    expected = set()
    for raw in (predecessor + successor).decode("ascii").splitlines():
        fields = raw.split("|")
        assert len(fields) == 16 and fields[0] == "r1"
        expected.add((fields[1], fields[2], fields[3], fields[4], fields[11], fields[12], fields[15]))
    assert len(expected) == 10
    sql = """
SELECT node, boot, logical_call, attempt, facts->>'next_hop_host',
       COALESCE(facts->>'next_hop_port', '0'), COALESCE(facts->>'retry_sip_code', '0')
FROM luminor.call_routing_attempt
"""
    result = subprocess.check_output(["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-c", sql], text=True, timeout=5)
    assert {tuple(row.split("|")) for row in result.splitlines()} == expected


def identity(info):
    return info.st_dev, info.st_ino


def rename(source, destination, mode):
    libc = ctypes.CDLL(None, use_errno=True)
    at_fdcwd = -100
    if libc.renameat2(at_fdcwd, os.fsencode(source), at_fdcwd, os.fsencode(destination), mode) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(source), None, str(destination))


def rotate(server, journal, workers):
    client = server.with_name("client.sock")
    owner = server.stat()
    assert stat.S_ISSOCK(owner.st_mode) and stat.S_IMODE(owner.st_mode) == 0o600
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as connection:
        connection.settimeout(5)
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        connection.bind(str(client))
        try:
            os.chown(client, owner.st_uid, owner.st_gid)
            client.chmod(0o600)
            request = {"jsonrpc": "2.0", "id": 1, "method": "evi_flat_rotate", "params": {"path_to_file": str(journal)}}
            connection.sendto(json.dumps(request).encode("ascii"), str(server))
            payload, control, flags, _ = connection.recvmsg(4096, socket.CMSG_SPACE(struct.calcsize("3i")))
            assert not flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC)
            credentials, = [struct.unpack("3i", data) for level, kind, data in control
                            if (level, kind) == (socket.SOL_SOCKET, socket.SCM_CREDENTIALS)]
            assert credentials[0] in workers and credentials[1] == owner.st_uid
            response = json.loads(payload)
            assert response.get("id") == 1 and "result" in response and "error" not in response, response
            return response["result"]
        finally:
            client.unlink()


def await_condition(check, detail, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(.2)
    raise AssertionError(detail)


def sample_value(expression, expected):
    return any(row["value"][1] == str(expected) for row in prom_query(expression))


def continuous(since):
    rows = prom_query("up[30s]")
    jobs = {row["metric"]["job"]: [value for stamp, value in row["values"] if stamp >= since] for row in rows}
    return jobs.keys() == {"cdr", "routing"} and all(len(v) >= 3 and set(v) == {"1"} for v in jobs.values())


def call(out, label):
    completed = subprocess.check_output([sys.executable, "-B", str(Path(__file__).with_name("check-cdr-evi-failure.py")),
                                         "failover"], timeout=15, text=True)
    reply = json.loads(completed)
    assert reply == {"primary": 503, "alternate": 200, "bye": 200}
    (out / f"{label}.json").write_text(completed)


def main(out, writer, unit, journal, commercial, mi):
    match = re.fullmatch(r"cdr-lab-([A-Za-z0-9]{8})-spool\.service", unit)
    assert match
    work = Path(f"/var/lib/luminor-cdr-lab.{match[1]}")
    assert journal == work / "routing-journal/events" and commercial == work / "evi-journal/events"
    assert mi == work / "live-rotation-mi/server.sock"
    ns_inode = Path("/proc/self/ns/net").stat().st_ino
    assert ns_inode != Path("/proc/1/ns/net").stat().st_ino
    assert ns_inode == Path(f"/proc/{writer}/ns/net").stat().st_ino
    assert ns_inode == Path(f"/run/netns/cdr-lab-{match[1]}").stat().st_ino
    helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-journal.py")))
    wait_for_counts = helpers["wait_for_counts"]
    cursor = Path("/var/lib", unit.removesuffix(".service") + "-routing", ".evi-journal-cursor")
    pending = journal.with_suffix(".pending")
    sealed = journal.with_suffix(".sealed")
    assert not os.path.lexists(pending) and not os.path.lexists(sealed)
    original = journal.stat()
    assert original.st_dev != commercial.stat().st_dev
    preexisting = journal.read_bytes().splitlines()
    assert len(preexisting) == 4

    call(out, "before-exchange")
    wait_for_counts((21, 3, 6))
    assert identity(journal.stat()) == identity(original)
    before = journal.read_bytes()
    def checkpointed():
        position = json.loads(cursor.read_text())
        return ((position["Device"], position["Inode"]) == identity(original)
                and position["Offset"] == len(before))
    await_condition(checkpointed, "routing cursor did not reach predecessor EOF")
    workers = descendants(writer)
    assert len(workers) > 1 and not no_open_inode(workers, identity(original))
    directory = os.open(journal.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pending.open("xb") as successor:
            os.fchown(successor.fileno(), original.st_uid, original.st_gid)
            os.fchmod(successor.fileno(), 0o640)
            os.fsync(successor.fileno())
            successor_identity = identity(os.fstat(successor.fileno()))
        os.fsync(directory)
        phase = {"predecessor": identity(original), "successor": successor_identity}
        with (out / "handoff.json").open("x") as manifest:
            json.dump(phase, manifest)
            manifest.flush()
            os.fsync(manifest.fileno())
        exchange_started_at = time.time()
        rename(journal, pending, 2)  # RENAME_EXCHANGE
        os.fsync(directory)
        assert identity(pending.stat()) == identity(original) and identity(journal.stat()) == successor_identity
        call(out, "before-mi")
        wait_for_counts((28, 4, 6))
        predecessor = pending.read_bytes()
        predecessor_records = len(predecessor.splitlines())
        successor_bytes_before_mi = journal.stat().st_size
        assert predecessor.startswith(before) and predecessor_records == 8, (predecessor_records, successor_bytes_before_mi)
        assert predecessor.endswith(b"\n") and successor_bytes_before_mi == 0 and checkpointed()
        await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_replay_up", 0)
                        and sample_value("luminor_sbc_cdr_journal_replay_up", 1)
                        and sample_value("luminor_sbc_routing_trace_journal_retained_bytes", len(predecessor))
                        and sample_value("luminor_sbc_routing_trace_journal_pending_bytes", len(predecessor) - len(before))
                        and continuous(exchange_started_at), "scrapes or replay diverged during the staged handoff")
        mi_result = rotate(mi, journal, workers)
        await_condition(lambda: descendants(writer) == workers and no_open_inode(workers, identity(original))
                        and descendants(writer) == workers,
                        "OpenSIPS workers did not release all predecessor descriptors")
        assert pending.read_bytes() == predecessor and journal.stat().st_size == 0
        with pending.open("rb") as old:
            os.fsync(old.fileno())
        rename(pending, sealed, 1)  # RENAME_NOREPLACE
        os.fsync(directory)
        call(out, "after-mi")
        wait_for_counts((35, 5, 10))
        assert descendants(writer) == workers and sealed.read_bytes() == predecessor
        successor_data = journal.read_bytes()
        assert successor_data.endswith(b"\n") and len(successor_data.splitlines()) == 2
        await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_pending_bytes", 0),
                        "successor cursor did not drain")
        position = json.loads(cursor.read_text())
        assert (position["Device"], position["Inode"]) == successor_identity and position["Offset"] == len(successor_data)
        verify_attempts(predecessor, successor_data)
        (out / "events.sealed").write_bytes(predecessor)
        (out / "events.active").write_bytes(successor_data)
    finally:
        os.close(directory)
    report = {"exchange_started_at": exchange_started_at, "writer": writer, "workers": sorted(workers),
              "predecessor_bytes": len(predecessor), "successor_bytes": len(successor_data),
              "predecessor_records": 8, "successor_records": 2, "counts": [35, 5, 10], "mi_result": mi_result,
              "predecessor_sha256": hashlib.sha256(predecessor).hexdigest(),
              "successor_sha256": hashlib.sha256(successor_data).hexdigest(), "cursor": position}
    (out / "rotation.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: live OpenSIPS writer appended before and after MI; journal drained without restarting the spool")


if __name__ == "__main__":
    out, writer, unit, journal, commercial, mi = sys.argv[1:]
    main(Path(out), int(writer), unit, Path(journal), Path(commercial), Path(mi))
