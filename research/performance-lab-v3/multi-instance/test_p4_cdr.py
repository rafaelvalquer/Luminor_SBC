import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from p4_cdr import (LIMIT, correlate_dialogs, digest, parse_journal, summarize_load_journal,
                    verify_active_projection, verify_load_cdr, verify_snapshot)


class P4CDRTests(unittest.TestCase):
    def setUp(self):
        self.lanes = [{"active_sip": [f"active-{i}"], "cancelled_sip": [f"cancelled-{i}"]} for i in range(4)]
        records = []
        for i, lane in enumerate(self.lanes):
            for offset, (key, final) in enumerate((("active_sip", 200), ("cancelled_sip", 487))):
                call = digest(f"logical-{i}-{offset}".encode())
                origin = digest(lane[key][0].encode())
                phases = [(1, "started", 0, 0), (4, "started", 0, 1), (5, "ended", final, 1)]
                if final == 200:
                    phases.append((2, "answered", 200, 0))
                phases.append((3, "ended", final, 0))
                for micros, (seq, phase, status, attempt) in enumerate(phases):
                    records.append(f"ryzen|{'a' * 32}|{call}|{origin}|123|cdr.{phase}|{seq}|1|{micros}|{status}|-|{attempt}\n")
        self.raw = "".join(records).encode()

    def test_full_call_correlation(self):
        format_name, rows = parse_journal(self.raw)
        calls = correlate_dialogs(self.lanes, rows)
        self.assertEqual(format_name, "v1")
        self.assertEqual(len(rows), 36)
        self.assertEqual([call["final_sip_code"] for call in calls].count(200), 4)
        self.assertEqual([call["final_sip_code"] for call in calls].count(487), 4)
        with self.assertRaisesRegex(ValueError, "fases CDR"):
            correlate_dialogs(self.lanes, rows[1:])

    def test_v2_frame_checksum(self):
        first_line = self.raw.splitlines()[0]
        frame = b"@LUMINOR-CDR/2@|" + digest(first_line).encode() + b"|" + first_line + b"|@END!\n"
        self.assertEqual(parse_journal(frame)[0], "v2")
        with self.assertRaisesRegex(ValueError, "checksum"):
            parse_journal(frame.replace(b"cdr.started", b"cdr.ended"))

    def test_live_snapshot_accepts_egress_200_before_commercial_bye(self):
        origins = {digest(lane["active_sip"][0].encode()) for lane in self.lanes}
        active = b"".join(line for line in self.raw.splitlines(keepends=True)
                          if line.split(b"|")[3].decode() in origins and line.split(b"|")[6] != b"3")
        counts = {"sessions": 4, "events": 16, "milestones": 16}
        with patch("p4_cdr.read_limited", side_effect=[active[:-2], active]), \
             patch("p4_cdr.time.sleep"), patch("p4_cdr.wait_projection", return_value=counts) as projection:
            evidence = verify_active_projection("fixture", "journal", 4)
        self.assertEqual(evidence, {"status": "PASS", "postgres": counts, "origin_sha256": sorted(origins)})
        self.assertEqual(len(projection.call_args.args[1]), 16)

    def test_postgres_snapshot_requires_matching_events_and_projections(self):
        _, rows = parse_journal(self.raw)
        events = []
        sessions = {}
        for row in rows:
            ids = dict(Node=row["node"], Boot=row["boot"], Call=row["logical_call"], Sequence=row["producer_sequence"])
            event = {"Identity": ids, "Leg": row["leg"], "Attempt": row["attempt"], "Kind": row["phase"],
                     "CDR": {"observed_at": datetime.fromtimestamp(row["observed_us"] / 1_000_000, timezone.utc).isoformat(),
                             "sip_response": row["sip_response"]}}
            events.append({"id": digest(json.dumps(ids, separators=(",", ":")).encode()) + ".cdr", "event": event})
            sessions[row["logical_call"]] = {key: row[key] for key in ("node", "boot", "logical_call")}
        projection = [row.copy() for row in rows]
        snapshot = {"counts": {"sessions": 8, "events": 36, "milestones": 36}, "events": events,
                    "sessions": list(sessions.values()), "milestones": projection}
        verify_snapshot(snapshot, rows)
        projection[0]["observed_us"] += 1
        with self.assertRaisesRegex(ValueError, "marcos PostgreSQL divergem"):
            verify_snapshot(snapshot, rows)


class P4LoadCDRTests(unittest.TestCase):
    def generate(self, path, calls):
        with path.open("wb") as stream:
            for index in range(calls):
                call = digest(f"logical-{index}".encode())
                origin = digest(f"sip-origin-{index}".encode())
                phases = ((1, "started", 0, 0), (4, "started", 1, 0), (5, "ended", 1, 200),
                          (2, "answered", 0, 200), (3, "ended", 0, 200))
                for seq, phase, attempt, code in phases:
                    stream.write(f"ryzen|{'a' * 32}|{call}|{origin}|123|cdr.{phase}|{seq}|1|{seq}|{code}|-|{attempt}\n".encode())

    def test_load_larger_than_canary_limit_reconciles_all_commits_and_spool_cursor(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            journal_path = root / "cdr.log"
            self.generate(journal_path, 400)
            stat = journal_path.stat()
            self.assertGreater(stat.st_size, LIMIT)
            expected, journal, _ = summarize_load_journal(journal_path, 400)
            self.assertEqual(journal["records"], 2000)
            self.assertEqual(expected["counts"], {"sessions": 400, "events": 2000, "milestones": 2000})
            state = root / "state"
            state.mkdir()
            cursor = {"Device": stat.st_dev, "Inode": stat.st_ino, "Offset": stat.st_size}
            (state / ".evi-journal-cursor").write_text(json.dumps(cursor))
            with patch("p4_cdr.read_snapshot", return_value=expected) as mock:
                evidence = verify_load_cdr(root, journal_path, 400, state_dir=state)
            self.assertEqual(mock.call_args.kwargs, {"mode": "summary"})
            self.assertEqual(evidence["spool"]["pending_events"], 0)
            self.assertEqual(evidence["sha256_by_relation"], expected["sha256"])

    def test_load_rejects_wrong_sql_digest_even_when_all_counts_match(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "cdr.log"
            self.generate(path, 1)
            expected, _, _ = summarize_load_journal(path, 1)
            expected["sha256"]["events"] = "0" * 64
            with patch("p4_cdr.read_snapshot", return_value=expected), self.assertRaisesRegex(ValueError, "divergem"):
                verify_load_cdr(root, path, 1)

    def test_load_rejects_duplicate_event_and_extra_call(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cdr.log"
            self.generate(path, 2)
            with self.assertRaisesRegex(ValueError, "além da contagem"):
                summarize_load_journal(path, 1)
            self.generate(path, 1)
            first, rest = path.read_bytes().split(b"\n", 1)
            path.write_bytes(first + b"\n" + first + b"\n" + rest)
            with self.assertRaisesRegex(ValueError, "fase ou sequência"):
                summarize_load_journal(path, 1)
