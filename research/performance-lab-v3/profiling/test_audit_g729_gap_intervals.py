from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_g729_gap_intervals import audit, summarize


class GapIntervalsTests(unittest.TestCase):
    def test_overlap_and_separate_intervals(self):
        result = summarize([(1, 1.5), (1.25, 2), (3, 4)], 1)
        self.assertEqual(result, [
            {"interval_after_sustained_ms": [0, 1000], "peak_overlapping_directions": 2},
            {"interval_after_sustained_ms": [2000, 3000], "peak_overlapping_directions": 1},
        ])

    def test_replay_may_only_add_gap_intervals(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)

            def write(name, data):
                path = root / name
                path.write_text(json.dumps(data), encoding="utf-8")
                return path

            result = write("result.json", {
                "window": {"start_epoch": 1, "end_epoch": 10},
                "p4_full_services": {
                    "cdr_at_window_start": {"query_start_epoch": 1.1, "query_end_epoch": 1.2},
                    "console_start_epoch": 2.25, "console_seen_by_epoch": 2.5,
                },
            })
            result_sha = sha256(result.read_bytes()).hexdigest()
            original = {
                "capacity_eligible": False,
                "result_sha256": result_sha,
                "supplemental_media": {
                    "status": "FAIL", "recorder_sha256": {"rtp-headers.pcap.gz": "capture"},
                    "headers": {
                        "window_epoch": [1, 10], "records": 50, "codec": "G729",
                        "directions": [{"long_media_gap": True, "ng_port": 22253,
                                        "ingress_max_gap_ms": 150, "egress_max_gap_ms": 375}],
                    },
                },
            }
            previous = write("previous.json", original)
            reference = write("reference.json", {"result_sha256": result_sha,
                                                "replay_sha256": sha256(previous.read_bytes()).hexdigest()})
            annotated = deepcopy(original)
            direction = annotated["supplemental_media"]["headers"]["directions"][0]
            direction["max_gap_intervals_epoch"] = {"ingress": [2, 2.15], "egress": [2, 2.375]}
            report = audit(previous, write("new.json", annotated), reference, result)
            self.assertFalse(report["capacity_eligible"])
            self.assertEqual(report["by_ng_port"][22253]["directions"], 1)
            self.assertEqual(report["by_ng_port"][22253]["directions_with_overlapping_maximum_ingress_gap"], 1)
            self.assertEqual(report["by_ng_port"][22253]["directions_with_maximum_egress_gap_overlapping_services"],
                             {"cdr_at_window_start": 0, "console_supervisor_envelope": 1})

            annotated["capacity_eligible"] = True
            with self.assertRaisesRegex(ValueError, "além dos intervalos"):
                audit(previous, write("new.json", annotated), reference, result)
            direction["max_gap_intervals_epoch"]["egress"][1] = 2.5
            with self.assertRaisesRegex(ValueError, "divergem da duração"):
                audit(previous, write("new.json", annotated), reference, result)


if __name__ == "__main__":
    unittest.main()
