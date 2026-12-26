import unittest

from audit_udp_measure import audit_arm, occupancy


class UdpMeasureAuditTest(unittest.TestCase):
    def test_occupancy_requires_samples_around_window_and_no_foreign_process(self):
        window = (1.5, 2.8, 0)
        self.assertTrue(occupancy([(1, ""), (2, ""), (3, "")], window)["eligible"])
        self.assertFalse(occupancy([(1, ""), (2, "qemu-system-x86"), (3, "")], window)["eligible"])
        self.assertFalse(occupancy([(1, ""), (4, "")], window)["eligible"])
        self.assertFalse(occupancy([(2, ""), (3, "")], window)["eligible"])

    def test_approved_arm_cannot_hide_a_timestamp_before_transmission(self):
        row = {"impl": "naive", "rep": "0", "timing_errors": "0", "gate": "PASS"}
        trace = [{"ordinal": "0", "tx_ns": "100", "rx_ns": "99"}]
        with self.assertRaisesRegex(ValueError, "inventário de timestamps divergente"):
            audit_arm(row, trace, 1, 10000)

    def test_failed_arm_cannot_publish_cpu_metrics(self):
        row = {"impl": "naive", "rep": "0", "timing_errors": "1", "gate": "FAIL",
               "process_cpu_ns": "10", "completion_wall_ns": ""}
        trace = [{"ordinal": "0", "tx_ns": "100", "rx_ns": "0"}]
        with self.assertRaisesRegex(ValueError, "métricas presentes em braço reprovado"):
            audit_arm(row, trace, 1, 10000)


if __name__ == "__main__":
    unittest.main()
