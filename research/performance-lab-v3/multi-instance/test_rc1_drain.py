from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))

from rc1_drain import ActiveDialogs, drain_snapshot, require_drained


class DrainTest(unittest.TestCase):
    quiet = {"entities": 0, "tuples": 0, "transactions": 0}

    def test_all_ports_are_observed_and_a_busy_second_set_refuses_the_gate(self):
        server = Path("/tmp/server.sock")
        with (patch("rc1_drain.sip_counts", return_value=self.quiet) as sip,
              patch("rc1_drain.ng.list_calls", return_value={"count": 0, "limit_reached": False}) as sessions,
              patch("rc1_drain.ng.statistics", side_effect=[
                  {"currentstatistics": {"sessionstotal": 0}},
                  {"currentstatistics": {"sessionstotal": 1}},
              ])):
            report = drain_snapshot(server, (22250, 22251))
        self.assertEqual(sip.call_count, 2)
        self.assertEqual([call.kwargs["port"] for call in sessions.call_args_list], [22250, 22251])
        self.assertEqual(report["media"]["22251"]["sessions"], 1)
        with self.assertRaisesRegex(ActiveDialogs, "22251"):
            require_drained(report)

    def test_tm_transaction_detected_even_without_a_media_offer(self):
        report = {"sip_before": self.quiet, "sip_after": {**self.quiet, "transactions": 1},
                  "media": {"22250": {"listed": 0, "sessions": 0, "truncated": False}}}
        with self.assertRaisesRegex(ActiveDialogs, "transações"):
            require_drained(report)
        require_drained({**report, "sip_after": self.quiet})

    def test_invalid_counter_or_duplicate_port_cannot_pass(self):
        server = Path("/tmp/server.sock")
        with self.assertRaisesRegex(ValueError, "duplicatas"):
            drain_snapshot(server, (22250, 22250))
        with (patch("rc1_drain.sip_counts", return_value=self.quiet),
              patch("rc1_drain.ng.list_calls", return_value={"count": 0, "limit_reached": False}),
              patch("rc1_drain.ng.statistics", return_value={"currentstatistics": {"sessionstotal": False}}),
              self.assertRaisesRegex(ValueError, "inválido")):
            drain_snapshot(server, (22250,))
