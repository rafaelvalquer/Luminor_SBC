"""Keep performance comparisons strict about CDR journal format and health."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from routing_benchmark_collector import Collector, at_eof, read_cdr_rows


ROW = f"fixture-node|{'a' * 32}|{'b' * 64}|opensips|0|cdr.started|1|1728000000|0|0|-|0".encode()
PROJECTION = f"fixture-node|{'a' * 32}|{'b' * 64}|cdr.started|1|0"


def frame(body):
    return b"@LUMINOR-CDR/2@|" + hashlib.sha256(body).hexdigest().encode("ascii") + b"|" + body + b"|@END!"


class JournalProjectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.journal = Path(directory.name, "commercial.journal")

    def test_formats_have_the_same_postgresql_projection(self):
        collector = Collector.__new__(Collector)
        collector.query = Mock(return_value=PROJECTION)
        self.journal.write_bytes(ROW + b"\n")
        collector.verify_projection(self.journal, None, "baseline")
        self.journal.write_bytes(frame(ROW) + b"\n")
        collector.verify_projection(self.journal, None, "baseline", cdr_format="v2")
        self.assertEqual(collector.query.call_count, 2)

    def test_rejects_unterminated_tampered_and_mixed_records(self):
        valid = frame(ROW)
        for journal_format, data in (
            ("v1", ROW),
            ("v2", valid),
            ("v2", valid.replace(b"cdr.started", b"cdr.ended") + b"\n"),
            ("v2", b"corrupt" + valid + b"\n"),
            ("v2", frame(ROW + b"x" * 4096) + b"\n"),
            ("v2", valid + valid + b"\n"),
            ("v2", valid + b"\n" + ROW + b"\n"),
            ("v1", ROW + b"\n" + valid + b"\n"),
            ("v2", frame(ROW.replace(b"|-|0", b"|@|0")) + b"\n"),
            ("v2", frame(ROW.replace(b"|0|cdr.started", b"|not-a-number|cdr.started")) + b"\n"),
        ):
            with self.subTest(journal_format=journal_format, data=data):
                self.journal.write_bytes(data)
                with self.assertRaisesRegex(RuntimeError, "invalid CDR journal"):
                    list(read_cdr_rows(self.journal, journal_format))

    def test_checkpoint_with_recorded_recovery_refuses_comparison(self):
        self.journal.write_bytes(frame(ROW) + b"\n")
        state = self.journal.parent
        cursor = state / ".evi-journal-cursor"
        info = self.journal.stat()
        position = {"Device": info.st_dev, "Inode": info.st_ino, "Offset": info.st_size}
        cursor.write_text(json.dumps(position))
        self.assertTrue(at_eof(state, self.journal))
        cursor.write_text(json.dumps({**position, "FrameGaps": 1, "FrameGapBytes": 64, "FrameGapChain": "a" * 64}))
        with self.assertRaisesRegex(RuntimeError, "unexpected CDR frame recovery"):
            at_eof(state, self.journal)


if __name__ == "__main__":
    unittest.main()
