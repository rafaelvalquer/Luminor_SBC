"""Tests for comparing Ladder history across the P8 restore."""

from pathlib import Path
from runpy import run_path
import unittest


digest = run_path(str(Path(__file__).with_name("check-p8-tls-restore.py")))["export_digest"]


class TLSHistoryTest(unittest.TestCase):
    def test_export_digest_is_independent_of_listing_order(self):
        def api(method, path, status, *, token):
            self.assertEqual((method, status, token), ("GET", 200, "fixture-token"))
            return {"trace": {"id": path.split("/")[1]}, "messages": []}

        self.assertEqual(digest(api, "fixture-token", ["a", "b"]), digest(api, "fixture-token", ["b", "a"]))
        self.assertNotEqual(digest(api, "fixture-token", ["a"]), digest(api, "fixture-token", ["a", "b"]))

    def test_export_digest_detects_diagnostic_and_milestone_changes(self):
        def history(transport, ending):
            return lambda *args, **kwargs: {
                "trace": {"id": "a"},
                "messages": [{"diagnostic": {"transport": transport, "sip_bytes": 200}}],
                "milestones": [{"phase": ending}],
            }

        expected = digest(history("tls", "cdr.ended"), "", ["a"])
        self.assertNotEqual(expected, digest(history("tcp", "cdr.ended"), "", ["a"]))
        self.assertNotEqual(expected, digest(history("tls", "cdr.started"), "", ["a"]))
