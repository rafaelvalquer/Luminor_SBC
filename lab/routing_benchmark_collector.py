"""Run the real CDR spool in the offline Routing Trace benchmark."""

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import time
from uuid import uuid4


PG_SOCKET = Path("/bench-pg")
PG_ENV = {"PGUSER": "postgres", "PGSSLMODE": "disable", "LC_ALL": "C"}
COUNTS = """
SELECT (SELECT count(*) FROM luminor.cdr_event),
       (SELECT count(*) FROM luminor.commercial_session),
       (SELECT count(*) FROM luminor.call_routing_attempt),
       (SELECT count(*) FROM luminor.routing_admission)
"""


class Collector:
    def __init__(self, binary, psql, evi_batch=False, *, pg_socket=PG_SOCKET, publisher_user="opensips"):
        self.binary = binary
        self.psql = psql
        self.evi_batch = evi_batch
        self.database = "postgres"
        self.run_id = uuid4().hex[:12]
        self.pg_socket = pg_socket.resolve(strict=True)
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", str(self.pg_socket)):
            raise RuntimeError("unsupported characters in the benchmark socket directory")
        socket_file = self.pg_socket / ".s.PGSQL.5432"
        if not socket_file.is_socket():
            raise RuntimeError("expected the offline benchmark PostgreSQL socket")
        settings = self.query("""
SELECT current_setting('cluster_name'), current_setting('listen_addresses'),
       current_setting('fsync'), current_setting('synchronous_commit'), current_setting('server_version_num')
""").split("|")
        if settings[:4] != ["luminor-routing-benchmark", "", "on", "on"] or not 170000 <= int(settings[4]) < 180000:
            raise RuntimeError(f"unexpected PostgreSQL benchmark settings: {settings}")
        self.settings = settings
        publisher = pwd.getpwnam(publisher_user)
        self.uid, self.gid = publisher.pw_uid, publisher.pw_gid
        if self.uid in (0, socket_file.stat().st_uid):
            raise RuntimeError("the benchmark SIP publisher requires a separate non-root UID")
        self.signaling_prefix = ["setpriv", f"--reuid={self.uid}", f"--regid={self.gid}", "--clear-groups", "--"]

    def query(self, sql):
        return subprocess.check_output([str(self.psql), "-XAtq", "-v", "ON_ERROR_STOP=1", "-c", sql],
                                       env={**PG_ENV, "PGHOST": str(self.pg_socket), "PGDATABASE": self.database}, text=True,
                                       timeout=10).strip()

    def start_block(self, index):
        self.database = "postgres"
        name = f"routing_bench_{self.run_id}_{index}"
        self.query(f"CREATE DATABASE {name} TEMPLATE routing_bench_template")
        self.database = name
        if self.counts() != (0, 0, 0, 0):
            raise RuntimeError("expected a fresh database for each benchmark block")

    def counts(self):
        return tuple(map(int, self.query(COUNTS).split("|")))

    def wal_bytes(self):
        return int(self.query("SELECT pg_wal_lsn_diff(pg_current_wal_insert_lsn(), '0/0')::bigint"))

    def prepare(self, directory, mode):
        directory.chmod(0o755)
        paths = {name: directory / name for name in ("state", "admission", "evi", "journal", "routing")}
        for path in paths.values():
            path.mkdir(mode=0o700)
        paths["journal"].chmod(0o750)
        os.chown(paths["journal"], self.uid, self.gid)
        cdr = paths["journal"] / "commercial.journal"
        trace = paths["journal"] / "routing.journal"
        for path in (cdr, trace) if mode != "baseline" else (cdr,):
            path.touch(mode=0o640)
            path.chmod(0o640)
            os.chown(path, self.uid, self.gid)
        credential = directory / "database.dsn"
        credential.touch(mode=0o600)
        credential.write_text(f"host={self.pg_socket} port=5432 dbname={self.database} user=postgres sslmode=disable\n")
        command = [str(self.binary), "--node", "fixture-node", "--state-dir", str(paths["state"]),
                   "--admission-socket", str(paths["admission"] / "events.sock"), "--evi-socket", str(paths["evi"] / "cdr.sock"),
                   "--evi-uid", str(self.uid), "--evi-gid", str(self.gid), "--evi-journal", str(cdr),
                   "--db-url-file", str(credential)]
        if self.evi_batch:
            command.append("--evi-batch")
        journals = [(paths["state"], cdr)]
        if mode != "baseline":
            command += ["--routing-state-dir", str(paths["routing"]), "--routing-journal", str(trace)]
            journals.append((paths["routing"], trace))
        return command, journals

    def wait_projection(self, process, previous, mode, calls, journals):
        delta = calls * 5, calls, calls if mode != "baseline" else 0, calls if mode == "trace" else 0
        expected = tuple(before + after for before, after in zip(previous, delta, strict=True))
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"benchmark spool exited with {process.returncode}")
            actual = self.counts()
            if any(value > limit for value, limit in zip(actual, expected, strict=True)):
                raise RuntimeError(f"benchmark PostgreSQL counts exceed expected: {actual}, expected {expected}")
            if actual == expected and all(at_eof(state, journal) for state, journal in journals):
                return delta
            time.sleep(.15)
        raise RuntimeError(f"benchmark projection did not drain: {actual}, expected {expected}")

    def verify_projection(self, cdr, trace, mode, *, cdr_format="v1"):
        milestones = ["|".join((row[0], row[1], row[2], row[5], row[6], row[9]))
                      for row in read_cdr_rows(cdr, cdr_format)]
        self.verify_rows(milestones, """
SELECT node, boot, logical_call, phase, producer_sequence, coalesce(sip_response, 0)
FROM luminor.cdr_milestone
""", "CDR milestones")
        if mode == "baseline":
            return
        trace_rows = [line.split("|") for line in trace.read_text().splitlines()]
        attempts = ["|".join(row[1:5]) for row in trace_rows if row[0] == "r1"]
        decisions = ["|".join((*row[1:4], *row[11:13])) for row in trace_rows if row[0] == "a1"]
        self.verify_rows(attempts, """
SELECT node, boot, logical_call, attempt FROM luminor.call_routing_attempt
""", "routing attempts")
        self.verify_rows(decisions, """
SELECT node, boot, transaction_digest, facts->>'cause', facts->>'sip_code' FROM luminor.routing_admission
""", "admission decisions")

    def verify_rows(self, expected, sql, label):
        if sorted(self.query(sql).splitlines()) != sorted(expected):
            raise RuntimeError(f"PostgreSQL {label} differ from the journals")


def read_cdr_rows(path, cdr_format):
    """Read intact CDR rows for the selected benchmark format."""
    if cdr_format not in ("v1", "v2"):
        raise ValueError("unsupported CDR journal format")
    start, end = b"@LUMINOR-CDR/2@|", b"|@END!"
    max_body_bytes = 4096
    max_record_bytes = max_body_bytes + 1  # terminating LF
    if cdr_format == "v2":
        max_record_bytes += len(start) + 64 + 1 + len(end)
    with path.open("rb") as stream:
        for number, line in enumerate(iter(lambda: stream.readline(max_record_bytes + 1), b""), 1):
            error = f"invalid CDR journal {cdr_format} record at line {number}"
            if len(line) > max_record_bytes:
                raise RuntimeError(f"{error}: record exceeds size limit")
            if not line.endswith(b"\n"):
                raise RuntimeError(f"{error}: missing final LF")
            body = line[:-1]
            if cdr_format == "v2":
                if not body.startswith(start) or not body.endswith(end):
                    raise RuntimeError(f"{error}: invalid frame markers")
                checksum, separator, body = body[len(start):-len(end)].partition(b"|")
                if not separator or b"@" in body or checksum != hashlib.sha256(body).hexdigest().encode("ascii"):
                    raise RuntimeError(f"{error}: invalid frame body or checksum")
            elif body.startswith(b"@"):
                raise RuntimeError(f"{error}: unexpected frame marker")
            try:
                fields = body.decode("utf-8").split("|")
            except UnicodeDecodeError as exc:
                raise RuntimeError(f"{error}: invalid UTF-8") from exc
            if (len(body) > max_body_bytes or len(fields) != 12 or
                    any(not re.fullmatch(r"[0-9]+", fields[i]) for i in (4, 6, 7, 8, 9, 11))):
                raise RuntimeError(f"{error}: invalid legacy row")
            yield fields


def at_eof(state, journal):
    path = state / ".evi-journal-cursor"
    try:
        position = json.loads(path.read_text())
    except FileNotFoundError:
        return False
    if any(position.get(field) for field in ("FrameGaps", "FrameGapBytes", "FrameGapChain")):
        raise RuntimeError("unexpected CDR frame recovery in the benchmark journal")
    info = journal.stat()
    return ((position["Device"], position["Inode"], position["Offset"]) == (info.st_dev, info.st_ino, info.st_size)
            and not any(state.glob("*.cdr")))
