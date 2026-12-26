import unittest

from audit_udp_measure import audit_arm, audit_releases, occupancy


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

    def test_release_audit_measures_wakeup_separately_from_send(self):
        row = {"impl": "naive", "rep": "0", "max_late_sender0_us": "0.090",
               "max_late_sender1_us": "0.160", "max_late_sender2_us": "0.009",
               "max_late_sender3_us": "0.009"}
        batches = {0: (1000, 1010, 1040, 1090), 1: (1250, 1390, 1400, 1410),
                   2: (1500, 1503, 1506, 1509), 3: (1750, 1753, 1756, 1759)}
        release = audit_releases(batches, row, period_ns=1000)
        self.assertEqual(release["max_wake_delay_us"], 0.140)
        self.assertEqual(release["max_send_us"], 0.050)
        self.assertEqual(release["late_batches"], [
            {"batch": 0, "sender": 1, "wake_delay_us": 0.140, "presend_us": 0.010, "send_us": 0.010},
        ])
        with self.assertRaisesRegex(ValueError, "cadência nominal divergente"):
            audit_releases({**batches, 1: (1251, 1390, 1400, 1410)}, row, period_ns=1000)
        overlapped = {**batches, 0: (1000, 1010, 1040, 2010), 4: (2000, 2005, 2008, 2011)}
        with self.assertRaisesRegex(ValueError, "lotes sobrepostos no produtor 0"):
            audit_releases(overlapped, row, period_ns=1000)


if __name__ == "__main__":
    unittest.main()
