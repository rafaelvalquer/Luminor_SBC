from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixed_health_units import HealthUnits, MAX_RUNTIME_S, REASONS, UNITS, verified_health


class HealthUnitsTest(unittest.TestCase):
    def setUp(self):
        self.units = {"sip": {"InvocationID": "a"*32}, "media": {"InvocationID": "b"*32}}
        self.snap = {"observed_at": "2026-12-20T08:00:10Z", "storage_available": True, "stale": False,
                     "components": [{"unit": unit, "process": "running", "functional": "healthy",
                                     "reason": reason, "invocation_id": identifier["InvocationID"]}
                                    for unit, reason, identifier in zip(UNITS, REASONS, self.units.values(), strict=True)],
                     "operations": {"node": "fixture-node", "storage_available": True,
                                    "availability": [{"unit": unit, "from": "2026-12-20T08:00:00Z",
                                                      "through": "2026-12-20T08:00:10Z", "available_ms": 10000}
                                                     for unit in (*UNITS, "optional-rc2.service")]},
                     "history": []}

    def test_thirty_minute_runtime_is_bounded(self):
        self.assertEqual(MAX_RUNTIME_S, 2070)
        name = "luminor_p8_ABCDEF12_1"
        with patch("mixed_health_units.process_cgroup", return_value="unexpected"):
            with self.assertRaisesRegex(RuntimeError, "declared slice"):
                HealthUnits(name, MAX_RUNTIME_S)
        with self.assertRaisesRegex(ValueError, "unexpected Health"):
            HealthUnits(name, MAX_RUNTIME_S + 1)

    def test_base_units_match_the_real_invocations(self):
        self.assertEqual(len(verified_health(self.snap, self.units)["availability"]), 2)
        for field, value in (("invocation_id", "b"*32), ("reason", "reserved"), ("functional", "unknown")):
            modified = deepcopy(self.snap)
            modified["components"][0][field] = value
            with self.assertRaisesRegex(RuntimeError, "two healthy lab units"):
                verified_health(modified, self.units)

    def test_only_new_health_samples_during_actual_active_probe_interval_count(self):
        units = HealthUnits.__new__(HealthUnits)
        units.identities = self.units
        queries = MagicMock()
        queries.request.return_value = self.snap
        base = {"observed_at": "2026-12-20T08:00:00Z"}
        started = datetime(2026, 12, 20, 8, 0, 3, tzinfo=timezone.utc)
        early = datetime(2026, 12, 20, 8, 0, 9, tzinfo=timezone.utc)
        observed = datetime(2026, 12, 20, 8, 0, 12, tzinfo=timezone.utc)
        self.assertIsNone(units.active_sample(queries, base, started, early))
        self.assertIsNotNone(units.active_sample(queries, base, started, observed))
        self.assertIsNone(units.active_sample(queries, self.snap, started, observed))
        self.snap["operations"]["availability"][0]["available_ms"] = 0
        with self.assertRaisesRegex(RuntimeError, "healthy coverage"):
            units.active_sample(queries, base, started, observed)


if __name__ == "__main__":
    unittest.main()
