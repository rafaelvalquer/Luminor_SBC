"""Prove an OpenSIPS writer handoff in the disposable Routing Trace suite."""

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import signal
import socket
import stat
import struct
import subprocess
import sys
import time

from prometheus_ingestion import prom_query

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "installer"))
import journal_rotation_recovery as recovery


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


def verify_attempts(*segments):
    expected = set()
    lines = b"".join(segments).decode("ascii").splitlines()
    for raw in lines:
        fields = raw.split("|")
        assert len(fields) == 16 and fields[0] == "r1"
        expected.add((fields[1], fields[2], fields[3], fields[4], fields[11], fields[12], fields[15]))
    assert len(expected) == len(lines)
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


def rotate(server, journal, workers, after_send=None):
    client = server.with_name(f"client-{os.getpid()}-{secrets.token_hex(3)}.sock")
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
            if after_send:
                after_send()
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


def checked_scope(writer, unit, journal, commercial, mi):
    match = re.fullmatch(r"cdr-lab-([A-Za-z0-9]{8})-spool\.service", unit)
    assert match
    work = Path(f"/var/lib/luminor-cdr-lab.{match[1]}")
    assert journal == work / "routing-journal/events" and commercial == work / "evi-journal/events"
    assert mi == work / "live-rotation-mi/server.sock"
    ns_inode = Path("/proc/self/ns/net").stat().st_ino
    assert ns_inode != Path("/proc/1/ns/net").stat().st_ino
    assert ns_inode == Path(f"/proc/{writer}/ns/net").stat().st_ino
    assert ns_inode == Path(f"/run/netns/cdr-lab-{match[1]}").stat().st_ino


def recovery_worker(cut, writer, unit, journal, commercial, mi):
    checked_scope(writer, unit, journal, commercial, mi)
    workers = descendants(writer)
    assert writer in workers and len(workers) > 1

    def reopen(predecessor):
        rotate(mi, journal, workers, lambda: recovery.cut_at("mi-sent", cut))
        await_condition(lambda: descendants(writer) == workers and no_open_inode(workers, predecessor)
                        and descendants(writer) == workers, "predecessor still has an open writer descriptor")

    report = recovery.resume(journal, workers[writer], rename, reopen, cut)
    print(json.dumps(report))


def archive_worker(cut, writer, unit, journal, commercial, mi, directory, rotation_id):
    checked_scope(writer, unit, journal, commercial, mi)
    cursor = Path("/var/lib", unit.removesuffix(".service") + "-routing", ".evi-journal-cursor")
    receipt = recovery.archive(journal, cursor, directory, rotation_id, rename, cut)
    print(json.dumps(receipt))


def exercise_expiration(out, archive, scopes, receipts):
    writer, unit, journal, commercial, mi = scopes
    first, second = receipts
    old_id, new_id = (item["rotation"]["id"] for item in receipts)
    age = 3600
    assert first["archived_at_ns"] < second["archived_at_ns"]
    now = first["archived_at_ns"] + age * 1_000_000_000
    assert os.stat(archive).st_dev != journal.stat().st_dev

    def sweep(clock, cut="none"):
        result = subprocess.run([sys.executable, "-B", __file__, "--expiry-worker", cut, str(writer),
                                 unit, str(journal), str(commercial), str(mi), str(archive), str(age), str(clock)],
                                capture_output=True, text=True, timeout=15)
        assert result.returncode == (0 if cut == "none" else -signal.SIGKILL), (cut, result.stderr)
        return json.loads(result.stdout) if cut == "none" else None

    assert sweep(now - 1) == []
    old_data, new_data = (archive / f"{rotation}.r1" for rotation in (old_id, new_id))
    old_tombstone = archive / f"{old_id}.expired.json"
    assert old_data.exists() and not old_tombstone.exists()
    free_before = os.statvfs(archive).f_bfree
    sweep(now, "expiry-mark")
    assert old_data.exists() and old_tombstone.exists() and not (archive / f"{old_id}.json").exists()
    sweep(now, "expiry-unlink")
    assert not old_data.exists() and old_tombstone.exists()
    assert sweep(now) == []
    storage = os.statvfs(archive)
    released = (storage.f_bfree - free_before) * storage.f_frsize
    assert released > 0 and not old_data.exists()
    owner = os.geteuid(), archive.stat().st_gid, 0o600
    assert recovery.inspect_segment(new_data, owner) == (second["bytes"], second["sha256"])
    assert recovery.read_manifest(old_tombstone) == first
    for name in (old_tombstone.name, f"{new_id}.json"):
        (out / name).write_bytes((archive / name).read_bytes())
    return {"expired": [old_id], "retained": [new_id],
            "expiry_cuts": {"expiry-mark": -signal.SIGKILL, "expiry-unlink": -signal.SIGKILL},
            "archive_device": archive.stat().st_dev, "journal_device": journal.stat().st_dev,
            "archive_bytes_released": released, "expiry_age_seconds": age}


def exercise_retention(out, writer, unit, journal, commercial, mi, workers, cursor, wait_for_counts,
                       execute_rotation, facts, initial_position):
    archive = out / "archive"
    expiry_mode = os.environ.get("LUMINOR_LAB_ROUTING_OPERATIONS") == "expire"
    if not expiry_mode:
        archive.mkdir(mode=0o700)
    original_entries = set(archive.iterdir())
    sealed = journal.with_suffix(".sealed")
    live_manifest = journal.with_suffix(".rotation.json")
    first_receipt = archive / f'{facts["id"]}.json'
    first_segment = archive / f'{facts["id"]}.r1'
    stale = out / "predecessor-cursor.json"
    with os.fdopen(os.open(stale, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
        json.dump(initial_position, output)
    try:
        recovery.archive(journal, stale, archive, facts["id"], rename)
    except RuntimeError as error:
        assert str(error) == "checkpoint has not reached the successor", error
    else:
        raise AssertionError("retention accepted a cursor still on the predecessor")
    assert sealed.exists() and set(archive.iterdir()) == original_entries
    cuts = []

    def execute_archive(rotation, cut="none"):
        completed = subprocess.run([sys.executable, "-B", __file__, "--archive-worker", cut, str(writer),
                                    unit, str(journal), str(commercial), str(mi), str(archive), rotation],
                                   capture_output=True, text=True, timeout=30)
        expected = 0 if cut == "none" else -signal.SIGKILL
        assert completed.returncode == expected, (cut, completed.returncode, completed.stderr)
        assert descendants(writer) == workers
        if expected:
            cuts.append({"cut": cut, "returncode": expected})
            return None
        return json.loads(completed.stdout)

    retained_before = sealed.stat().st_size + journal.stat().st_size
    await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_retained_bytes", retained_before),
                    "retained metric did not include first predecessor")
    execute_archive(facts["id"], "archive-copy")
    assert first_segment.is_file() and sealed.is_file() and not first_receipt.exists()
    execute_archive(facts["id"], "archive-receipt")
    assert first_receipt.is_file() and sealed.is_file()
    execute_archive(facts["id"], "archive-unlink")
    assert not sealed.exists() and live_manifest.is_file()
    first = execute_archive(facts["id"])
    assert not live_manifest.exists()
    retained_after = journal.stat().st_size
    assert retained_after < retained_before
    await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_retained_bytes", retained_after),
                    "retained metric did not drop after first archive")

    second_facts = execute_rotation("none", "sealed")
    assert second_facts["id"] != facts["id"] and second_facts["predecessor"] == facts["successor"]
    # A delayed retry for the first archive cannot remove the second predecessor.
    assert execute_archive(facts["id"]) == first
    assert identity(sealed.stat()) == tuple(second_facts["predecessor"])
    call(out, "second-rotation")
    counts = (49, 7, 14)
    wait_for_counts(counts)
    await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_pending_bytes", 0),
                    "second successor cursor did not drain")
    position = json.loads(cursor.read_text())
    assert (position["Device"], position["Inode"], position["Offset"]) == (*second_facts["successor"], journal.stat().st_size)
    second = execute_archive(second_facts["id"])
    assert not sealed.exists() and not live_manifest.exists()
    final_active = journal.read_bytes()
    second_segment = archive / f'{second_facts["id"]}.r1'
    verify_attempts(first_segment.read_bytes(), second_segment.read_bytes(), final_active)
    (out / "events.active").write_bytes(final_active)
    expiration = {}
    if expiry_mode:
        old_evidence = first_segment.read_bytes()
        expiration = exercise_expiration(out, archive, (writer, unit, journal, commercial, mi), (first, second))
        rejected = subprocess.run([sys.executable, "-B", __file__, "--archive-worker", "none", str(writer),
                                   unit, str(journal), str(commercial), str(mi), str(archive), facts["id"]],
                                  capture_output=True, text=True, timeout=15)
        assert rejected.returncode == 1 and "archive retention has expired" in rejected.stderr
        wait_for_counts(counts)
        assert journal.read_bytes() == final_active and json.loads(cursor.read_text()) == position
        call(out, "after-expiry")
        counts = (56, 8, 16)
        wait_for_counts(counts)
        final_active = journal.read_bytes()
        await_condition(lambda: json.loads(cursor.read_text())["Offset"] == len(final_active),
                        "cursor did not drain the call after expiration")
        position = json.loads(cursor.read_text())
        assert (position["Device"], position["Inode"]) == tuple(second_facts["successor"])
        verify_attempts(old_evidence, second_segment.read_bytes(), final_active)
        (out / "events.active").write_bytes(final_active)
    return {"counts": counts, "archive_cuts": cuts, "archives": [first, second],
            "retained_before_archive": retained_before, "retained_after_first_archive": retained_after,
            "live_retained_bytes": len(final_active), "cursor": position, "stale_cursor_rejected": True, **expiration}


def exercise_recovery(out, writer, unit, journal, commercial, mi, workers, cursor, before, wait_for_counts):
    filesystem = subprocess.check_output(["findmnt", "-n", "-T", str(journal.parent), "-o", "FSTYPE"],
                                         text=True, timeout=5).strip()
    assert filesystem not in ("tmpfs", "ramfs")
    pending = journal.with_suffix(".pending")
    sealed = journal.with_suffix(".sealed")
    prepared = journal.with_suffix(".next")
    manifest = journal.with_suffix(".rotation.json")
    original_identity = identity(journal.stat())
    stopped = []

    def execute(cut, phase):
        completed = subprocess.run([sys.executable, "-B", __file__, "--recovery-worker", cut, str(writer),
                                    unit, str(journal), str(commercial), str(mi)],
                                   capture_output=True, text=True, timeout=30)
        expected = 0 if cut == "none" else -signal.SIGKILL
        assert completed.returncode == expected, (cut, completed.returncode, completed.stderr)
        facts = recovery.read_manifest(manifest)
        owner = journal.stat().st_uid, journal.stat().st_gid
        assert recovery.classify(recovery.snapshot(journal, owner), facts) == phase
        assert descendants(writer) == workers
        if expected:
            stopped.append({"cut": cut, "returncode": completed.returncode, "state": phase})
        return facts

    initial_position = json.loads(cursor.read_text())
    facts = execute("manifest", "prepared")
    assert identity(prepared.stat()) == tuple(facts["successor"]) and not pending.exists()
    started = time.time()
    execute("pending", "staged")
    assert identity(journal.stat()) == original_identity and not prepared.exists()
    execute("exchange", "exchanged")
    assert identity(pending.stat()) == original_identity and journal.stat().st_size == 0
    call(out, "exchange-controller-killed")
    wait_for_counts((28, 4, 6))
    predecessor = pending.read_bytes()
    assert predecessor.startswith(before) and predecessor.endswith(b"\n") and len(predecessor.splitlines()) == 8
    assert journal.stat().st_size == 0
    execute("mi-sent", "exchanged")
    execute("mi", "exchanged")
    assert no_open_inode(workers, original_identity) and pending.read_bytes() == predecessor
    call(out, "mi-controller-killed")
    wait_for_counts((35, 5, 6))
    assert len(journal.read_bytes().splitlines()) == 2 and pending.read_bytes() == predecessor
    position = json.loads(cursor.read_text())
    assert (position["Device"], position["Inode"], position["Offset"]) == (*original_identity, len(before))
    await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_replay_up", 0)
                    and sample_value("luminor_sbc_cdr_journal_replay_up", 1)
                    and sample_value("luminor_sbc_routing_trace_journal_retained_bytes", len(predecessor) + journal.stat().st_size)
                    and continuous(started), "both scrapes must stay up while rotation is interrupted")
    execute("sealed", "sealed")
    wait_for_counts((35, 5, 10))
    execute("none", "sealed")
    call(out, "resumed-after-seal")
    wait_for_counts((42, 6, 12))
    successor = journal.read_bytes()
    assert len(successor.splitlines()) == 4 and successor.endswith(b"\n") and sealed.read_bytes() == predecessor
    await_condition(lambda: sample_value("luminor_sbc_routing_trace_journal_pending_bytes", 0), "cursor did not drain")
    position = json.loads(cursor.read_text())
    assert (position["Device"], position["Inode"], position["Offset"]) == (*facts["successor"], len(successor))
    assert not pending.exists() and not prepared.exists() and descendants(writer) == workers
    verify_attempts(predecessor, successor)
    (out / "events.sealed").write_bytes(predecessor)
    (out / "events.active").write_bytes(successor)
    (out / "handoff.json").write_text(json.dumps(facts, indent=2) + "\n")
    report = {"exchange_started_at": started, "writer": writer, "workers": sorted(workers), "cuts": stopped,
              "filesystem": filesystem,
              "predecessor_bytes": len(predecessor), "successor_bytes": len(successor), "counts": [42, 6, 12],
              "predecessor_sha256": hashlib.sha256(predecessor).hexdigest(),
              "successor_sha256": hashlib.sha256(successor).hexdigest(), "cursor": position}
    if os.environ.get("LUMINOR_LAB_ROUTING_OPERATIONS") in ("retain", "expire"):
        report.update(exercise_retention(out, writer, unit, journal, commercial, mi, workers, cursor,
                                         wait_for_counts, execute, facts, initial_position))
    (out / "rotation.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: six controller deaths, same OpenSIPS writer, ordered recovery from manifest and inodes")


def main(out, writer, unit, journal, commercial, mi):
    checked_scope(writer, unit, journal, commercial, mi)
    helpers = runpy.run_path(str(Path(__file__).with_name("check-routing-journal.py")))
    wait_for_counts = helpers["wait_for_counts"]
    cursor = Path("/var/lib", unit.removesuffix(".service") + "-routing", ".evi-journal-cursor")
    pending = journal.with_suffix(".pending")
    sealed = journal.with_suffix(".sealed")
    assert not os.path.lexists(pending) and not os.path.lexists(sealed)
    original = journal.stat()
    recovery_mode = os.environ.get("LUMINOR_LAB_ROUTING_OPERATIONS") in ("recover", "retain", "expire")
    assert (original.st_dev == commercial.stat().st_dev) == recovery_mode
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
    if recovery_mode:
        exercise_recovery(out, writer, unit, journal, commercial, mi, workers, cursor, before, wait_for_counts)
        return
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
    if sys.argv[1] == "--expiry-worker":
        _, cut, writer, unit, journal, commercial, mi, archive, age, clock = sys.argv[1:]
        journal, commercial, mi = map(Path, (journal, commercial, mi))
        checked_scope(int(writer), unit, journal, commercial, mi)
        print(json.dumps(recovery.expire(journal, Path(archive), int(age), rename, now_ns=int(clock), cut=cut)))
        sys.exit(0)
    if sys.argv[1] == "--archive-worker":
        _, cut, writer, unit, journal, commercial, mi, directory, rotation_id = sys.argv[1:]
        archive_worker(cut, int(writer), unit, Path(journal), Path(commercial), Path(mi), Path(directory), rotation_id)
        sys.exit(0)
    if sys.argv[1] == "--recovery-worker":
        _, cut, writer, unit, journal, commercial, mi = sys.argv[1:]
        recovery_worker(cut, int(writer), unit, Path(journal), Path(commercial), Path(mi))
        sys.exit(0)
    out, writer, unit, journal, commercial, mi = sys.argv[1:]
    main(Path(out), int(writer), unit, Path(journal), Path(commercial), Path(mi))
