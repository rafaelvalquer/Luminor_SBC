import unittest

from hold_sip import joint_window, NANOSECONDS
from routed_calibration import command


class HoldTopologyTest(unittest.TestCase):
    def test_inverted_roles_keep_physical_host_locks(self):
        sbc = command("sbc", "0" * 12, b"index", (10, 30), "lightsail")
        generator = command("generator", "0" * 12, None, (10, 30), "hostinger")
        self.assertEqual(sbc[-2], "luminor-sbc-lab")
        self.assertIn("sudo -n systemd-run", sbc[-1])
        self.assertIn("aws-suite.lock", sbc[-1])
        self.assertEqual(generator[-2], "luminor-hostinger-vps")
        self.assertIn("/run/luminor-p7-native.lock", generator[-1])
        self.assertNotIn("sudo -n", generator[-1])

    def test_lightsail_refuses_sbc_without_runtime(self):
        with self.assertRaises(ValueError):
            command("sbc", "0" * 12, None, (10, 30), "lightsail")

    def test_joint_window_uses_intersection(self):
        def span(start, end):
            return {"plateau_start_ns": start * NANOSECONDS, "plateau_end_ns": end * NANOSECONDS}
        result = joint_window(span(0, 80), span(10, 73), 60)
        self.assertEqual(result["window_start_ns"], 11_500_000_000)
        with self.assertRaises(ValueError):
            joint_window(span(0, 70), span(15, 80), 60)


if __name__ == "__main__":
    unittest.main()
