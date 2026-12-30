import runpy
import unittest
from pathlib import Path


parse_media_metrics = runpy.run_path(
    str(Path(__file__).with_name("check-routing-v2-deploy.py"))
)["parse_media_metrics"]


class MediaMetricsTests(unittest.TestCase):
    prefix = "luminor_sbc_rtpengine_"
    counters = {
        "relayed_packets_total": 54,
        "relay_errors_total": 0,
        "rejected_sessions_total": 3,
    }

    def test_legacy_counters_and_dual_primary_counters_match_console(self):
        gauge = f"{self.prefix}sessions 1\n"
        legacy = gauge + "".join(
            f"{self.prefix}{name} {value}\n" for name, value in self.counters.items()
        )
        dual = gauge + self.dual_counters()
        expected = {"sessions": 1, **self.counters}
        self.assertEqual(parse_media_metrics(legacy.encode()), expected)
        self.assertEqual(parse_media_metrics(dual.encode()), expected)

    def test_rejects_duplicate_unpaired_and_unknown_relay_series(self):
        dual = self.dual_counters()
        duplicate = dual + f'{self.prefix}relayed_packets_total{{relay="standard"}} 11\n'
        missing = "\n".join(
            line for line in dual.splitlines() if 'rejected_sessions_total{relay="standard"}' not in line
        )
        unknown = dual.replace('relay="standard"', 'relay="unknown"', 1)
        for invalid in (duplicate, missing, unknown):
            with self.subTest(invalid=invalid), self.assertRaises(AssertionError):
                parse_media_metrics(invalid.encode())

    def dual_counters(self):
        return "".join(
            f'{self.prefix}{name}{{relay="primary"}} {value}\n'
            f'{self.prefix}{name}{{relay="standard"}} {value + 11}\n'
            for name, value in self.counters.items()
        )


if __name__ == "__main__":
    unittest.main()
