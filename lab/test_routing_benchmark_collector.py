"""Keep performance comparisons strict about CDR journal format and health."""

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from routing_benchmark_collector import Collector, at_eof, media_observation, read_cdr_rows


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

    def test_mixed_media_projection_checks_exact_quality_and_counts_bytes(self):
        collector = Collector.__new__(Collector)
        trace = self.journal.parent / "routing.journal"
        key = ["fixture-node", "a" * 32, "b" * 64, 1]
        common = ("|" + "|".join(map(str, key)) + "|1800000000|12|" + "c" * 64
                  + "|br2|8|1376|0|2|60|0|8|1376|0|1|32|0").encode()
        m1 = b"m1" + common + b"\n"
        m2 = b"m2" + common + b"|22|11|2|0|0|41|-|11|22|1|25|9|34|25470\n"
        _, baseline = media_observation(m1)
        self.assertNotIn("rtcp_quality", baseline["ingress"])
        self.journal.write_bytes(ROW.replace(b"|cdr.started|", b"|cdr.ended|").replace(b"|0|0|-|0", b"|0|200|-|1") + b"\n")
        trace.write_bytes(("r1|" + "|".join(map(str, key)) + "|1800000000|0|pbx\n").encode() + m2)
        expected = {**baseline, "ingress": {**baseline["ingress"], "rtcp_quality": {
            "reporter_ssrc": 22, "reported_source_ssrc": 11, "samples": 2, "jitter_ms": 0,
            "reported_loss_percent": 0, "mos_tenths": 41,
        }}, "egress": {**baseline["egress"], "rtcp_quality": {
            "reporter_ssrc": 11, "reported_source_ssrc": 22, "samples": 1, "jitter_ms": 25,
            "reported_loss_percent": 9, "mos_tenths": 34, "round_trip_leg_us": 25470,
        }}}
        collector.query = Mock(return_value=json.dumps([*key, expected["observed_us"], expected]))
        result = collector.verify_media_projection(self.journal, trace, enabled=True,
                                                   calls_by_ingress={"pbx": 1}, cdr_format="v1")
        self.assertEqual(result["media_observation_journal_bytes"], len(m2))
        for leg, field, value in (("egress", "jitter_ms", 26), ("ingress", "jitter_ms", False),
                                  ("ingress", "round_trip_leg_us", 0)):
            with self.subTest(leg=leg, field=field, value=value):
                corrupt = copy.deepcopy(expected)
                corrupt[leg]["rtcp_quality"][field] = value
                collector.query.return_value = json.dumps([*key, corrupt["observed_us"], corrupt])
                with self.assertRaisesRegex(RuntimeError, "facts differ"):
                    collector.verify_media_projection(self.journal, trace, enabled=True,
                                                      calls_by_ingress={"pbx": 1}, cdr_format="v1")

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
