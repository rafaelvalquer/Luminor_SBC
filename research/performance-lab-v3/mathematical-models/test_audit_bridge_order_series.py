from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_bridge_order_series import audit_series, check_coverage, check_manifest, estimate


def pair(order, ratio):
    return {"order": order, "log_ratio": math.log(ratio)}


class EstimateTests(unittest.TestCase):
    def test_balances_orders_even_with_an_extra_forward_pair(self):
        forward, reverse = (1125, 1250), (1250, 1125)
        result = estimate([pair(forward, 1.32), pair(forward, 1.32), pair(reverse, 1.1 / 1.2)])
        self.assertAlmostEqual(result["order_adjusted_target_change_pct"], 10)
        self.assertAlmostEqual(result["second_position_change_pct"], 20)
        self.assertEqual(result["pairs_by_order"], {"forward": 2, "reverse": 1})
        self.assertEqual(result["classification"], "DESCRITIVO_SEM_REPETIÇÃO_NAS_DUAS_ORDENS")

    def test_cannot_separate_target_and_position_from_one_order(self):
        result = estimate([pair((1250, 1125), 0.9), pair((1250, 1125), 0.95)])
        self.assertIsNone(result["order_adjusted_target_change_pct"])
        self.assertIsNone(result["second_position_change_pct"])

    def test_rejected_reuse_of_the_same_result_in_disjoint_pairs(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        first = dict(start=start, end=start + timedelta(seconds=1),
                     arms=[{"result_sha256": "a"}, {"result_sha256": "b"}])
        second = dict(start=start + timedelta(seconds=2), end=start + timedelta(seconds=3),
                      arms=[{"result_sha256": "b"}, {"result_sha256": "c"}])
        with patch("audit_bridge_order_series.read_pair", side_effect=[(first, 0), (second, 0)]):
            with self.assertRaisesRegex(ValueError, "repete braços"):
                audit_series([Path("first"), Path("second")])


class EvidenceTests(unittest.TestCase):
    def test_refuses_manifest_which_does_not_seal_inputs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "pair-evidence.sha256").write_text("0" * 64 + "  ./pair.json\n")
            with self.assertRaisesRegex(ValueError, "fora do manifesto"):
                check_manifest(path)

    def test_rejects_monitor_idle_gap_and_late_or_stale_start(self):
        check_coverage(list(range(25)), 2.5, 22.5)
        for samples in (list(range(24, 31)), [0, 1, *range(8, 31)], [0, 2, *range(7, 31)]):
            with self.subTest(samples=samples):
                with self.assertRaisesRegex(ValueError, "Cobertura temporal"):
                    check_coverage(samples, 4.5, 22.5)
        with self.assertRaisesRegex(ValueError, "Cobertura temporal"):
            check_coverage([*range(12), *range(15, 25)], 4.5, 22.5)
