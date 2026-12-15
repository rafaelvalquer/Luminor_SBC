"""Run the real CDR spool in the offline Routing Trace benchmark."""

from collections import Counter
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

    def counts(self, *, include_media=False):
        sql = COUNTS
        if include_media:
            sql += ", (SELECT count(*) FROM luminor.call_media_attempt)"
        return tuple(map(int, self.query(sql).split("|")))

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

    def wait_projection(self, process, previous, mode, calls, journals, *, expected_media=None):
        delta = calls * 5, calls, calls if mode != "baseline" else 0, calls if mode == "trace" else 0
        expected = tuple(before + after for before, after in zip(previous, delta, strict=True))
        if expected_media is not None:
            expected += (expected_media,)
        actual = None
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(f"benchmark spool exited with {process.returncode}")
            # A momentary EOF of the routing journal does not prove the
            # asynchronous media writer has published its last observation.
            actual = self.counts(include_media=expected_media is not None)
            if any(value > limit for value, limit in zip(actual, expected, strict=True)):
                raise RuntimeError(f"benchmark PostgreSQL counts exceed expected: {actual}, expected {expected}")
            if actual == expected and all(at_eof(state, journal) for state, journal in journals):
                return delta
            time.sleep(.15)
        if expected_media is not None:
            media = actual[-1] if actual is not None else None
            raise TimeoutError(f"benchmark projection did not drain: {actual}, expected {expected}; "
                               f"media observations projected: {media}, expected {expected_media}")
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

    def verify_media_projection(self, cdr, trace, *, enabled, calls_by_ingress, cdr_format):
        # Select answered egress attempts, ignoring the commercial BYE milestone.
        answered = {
            (*row[:3], int(row[11])) for row in read_cdr_rows(cdr, cdr_format)
            if row[5] == "cdr.ended" and row[9] == "200" and int(row[11]) > 0
        }
        ingress = {}
        measurements = {}
        media_bytes = 0
        with trace.open("rb") as stream:
            for raw in stream:
                if raw.startswith(b"r1|"):
                    row = raw.rstrip(b"\n").decode("ascii").split("|")
                    key = (*row[1:4], int(row[4]))
                    if key in ingress:
                        raise RuntimeError("duplicate routing attempt in mixed workload")
                    ingress[key] = row[7]
                elif raw.startswith((b"m1|", b"m2|")):
                    key, facts = media_observation(raw)
                    if key in measurements:
                        raise RuntimeError("duplicate media observation in mixed workload")
                    measurements[key] = facts
                    media_bytes += len(raw)
        if answered != ingress.keys() or Counter(ingress.values()) != calls_by_ingress:
            raise RuntimeError("answered egress attempts do not reconcile by ingress")
        measured_by_ingress = Counter(ingress[key] for key in measurements.keys() & ingress.keys())
        if measurements.keys() != (answered if enabled else set()):
            raise RuntimeError(f"unexpected media observation coverage: got {len(measurements)} by {dict(measured_by_ingress)}, "
                               f"missing {len(answered - measurements.keys()) if enabled else 0}, "
                               f"extra {len(measurements.keys() - (answered if enabled else set()))}")
        if any(facts[leg].get("rtp", {}).get("packets", 0) <= 0
               for facts in measurements.values() for leg in ("ingress", "egress")):
            raise RuntimeError("expected measured RTP on both legs of every observed attempt")
        actual = {}
        for line in self.query("""
SELECT jsonb_build_array(node, boot, logical_call, attempt, observed_us, facts)
FROM luminor.call_media_attempt
""").splitlines():
            node, boot, call_id, attempt, observed_us, facts = json.loads(line)
            key = node, boot, call_id, attempt
            if key in actual or observed_us != facts.get("observed_us"):
                raise RuntimeError("invalid PostgreSQL media observation identity")
            actual[key] = facts
        # Python equality treats booleans as integers. Compare canonical JSON
        # so a corrupted SQL boolean never matches a measured zero or one.
        if actual.keys() != measurements.keys() or any(
            json.dumps(actual[key], sort_keys=True) != json.dumps(facts, sort_keys=True)
            for key, facts in measurements.items()
        ):
            raise RuntimeError("PostgreSQL media facts differ from the mixed journal")
        return {
            "media_observation_count": len(measurements),
            "media_observation_journal_bytes": media_bytes,
            "media_observations_by_ingress": {name: measured_by_ingress[name] for name in calls_by_ingress},
        }

    def verify_rows(self, expected, sql, label):
        if sorted(self.query(sql).splitlines()) != sorted(expected):
            raise RuntimeError(f"PostgreSQL {label} differ from the journals")


def media_observation(raw):
    """Decode the media disk formats independently of the spool decoder."""
    if not raw.endswith(b"\n") or len(raw) > 768:
        raise RuntimeError("incomplete or oversized media observation")
    fields = raw[:-1].decode("ascii").split("|")
    if len(fields) != {"m1": 21, "m2": 35}.get(fields[0]):
        raise RuntimeError("invalid media observation version or length")
    _, node, boot, call_id, attempt, seconds, micros, digest, branch, *streams = fields
    if (not all(re.fullmatch(r"[0-9]+", value) for value in (attempt, seconds, micros))
            or not 1 <= int(attempt) < 2**32 or not 1 <= int(seconds) <= 253402300799
            or int(micros) >= 1_000_000 or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or (branch != "-" and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}", branch))):
        raise RuntimeError("invalid media observation identity")
    observed_us = int(seconds) * 1_000_000 + int(micros)
    facts = {"attempt": int(attempt), "observed_us": observed_us, "ng_session_sha256": digest}
    if branch != "-":
        facts["ng_branch"] = branch
    for offset, leg in ((0, "ingress"), (6, "egress")):
        facts[leg] = {}
        for index, stream in ((offset, "rtp"), (offset + 3, "rtcp")):
            readings = streams[index:index + 3]
            if readings == ["-"] * 3:
                continue
            if any(not re.fullmatch(r"[0-9]+", value) or int(value) >= 2**63 for value in readings):
                raise RuntimeError("invalid media counter triple")
            facts[leg][stream] = dict(zip(("packets", "bytes", "errors"), map(int, readings), strict=True))
    if fields[0] == "m2":
        legs = ("ingress", "egress")
        quality = {}
        for index, leg in enumerate(legs):
            offset = 21 + index * 7
            sample = media_quality(fields[offset:offset + 7])
            if sample is None:
                continue
            peer = legs[1 - index]
            if (sample["samples"] > facts[leg].get("rtcp", {}).get("packets", 0)
                    or facts[peer].get("rtp", {}).get("packets", 0) == 0):
                raise RuntimeError("quality observation has no corresponding media counters")
            quality[leg] = sample
            facts[leg]["rtcp_quality"] = sample
        if not quality:
            raise RuntimeError("m2 media observation has no quality")
        if len(quality) == 2:
            left, right = (quality[leg] for leg in legs)
            if (left["reporter_ssrc"], left["reported_source_ssrc"]) != (right["reported_source_ssrc"], right["reporter_ssrc"]):
                raise RuntimeError("quality SSRCs disagree between legs")
    return (node, boot, call_id, int(attempt)), facts


def media_quality(fields):
    if fields == ["-"] * 7:
        return None
    names = ("reporter_ssrc", "reported_source_ssrc", "samples", "jitter_ms",
             "reported_loss_percent", "mos_tenths", "round_trip_leg_us")
    present = fields[:6] if fields[-1] == "-" else fields
    if any(not re.fullmatch(r"[0-9]+", field) or int(field) >= 2**32 for field in present):
        raise RuntimeError("invalid quality observation")
    sample = dict(zip(names[:len(present)], map(int, present), strict=True))
    if (sample["reporter_ssrc"] == sample["reported_source_ssrc"] or sample["samples"] == 0
            or sample["reported_loss_percent"] > 100 or not 10 <= sample["mos_tenths"] <= 50
            or not 1 <= sample.get("round_trip_leg_us", 1) <= 10_000_000):
        raise RuntimeError("invalid quality observation")
    return sample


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
