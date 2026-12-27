from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_docker_pair import compare, reject_observed_host_contention


class DockerPairTest(unittest.TestCase):
    def arms(self):
        dual = {"instances": 2, "start": "2026-12-27T12:00:00+00:00", "end": "2026-12-27T12:05:00+00:00",
                "active_calls_avg": 501.0, "caps": 10.0, "ng_packets_per_second": 50000, "cpu_us_per_packet": 16.0}
        control = dict(dual, instances=1, start="2026-12-27T12:10:00+00:00", end="2026-12-27T12:15:00+00:00",
                       cpu_us_per_packet=20.0)
        return (dual, {"quiet_ms": 160}), (control, {"quiet_ms": 160})

    def test_reports_dual_cost_relative_to_control_regardless_of_order(self):
        self.assertAlmostEqual(compare(self.arms()), -20.0)

    def test_rejects_profile_drift_load_drift_and_overlap(self):
        first, second = self.arms()
        with self.assertRaisesRegex(ValueError, "perfis diferentes.*quiet_ms"):
            compare((first, (second[0], {"quiet_ms": 0})))
        with self.assertRaisesRegex(ValueError, "carga entregue: ng_packets_per_second"):
            compare((first, (dict(second[0], ng_packets_per_second=49000), second[1])))
        with self.assertRaisesRegex(ValueError, "sobrepostas"):
            compare((second, first))

    def test_host_observations_are_scoped_to_sustained_window(self):
        window = {"start_epoch": 0, "end_epoch": 10}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "host-observations.tsv"
            reject_observed_host_contention(path, window)
            path.write_text("1969-12-31T23:59:59+00:00\tbench\t0\t123\n"
                            "1970-01-01T00:00:00+00:00\tbench\t1\t\n"
                            "1970-01-01T00:00:10+00:00\tbench\t0\t123\n", encoding="utf-8")
            reject_observed_host_contention(path, window)
            for row, message in (("bench\t0\t123", "concorrência"),
                                 ("bench,outro\t1\t", "concorrência"),
                                 ("bench\t2\t", "incompleta")):
                path.write_text(f"1969-12-31T21:00:05.5000000-03:00\t{row}\n", encoding="utf-8-sig")
                with self.subTest(row=row), self.assertRaisesRegex(ValueError, message):
                    reject_observed_host_contention(path, window)
