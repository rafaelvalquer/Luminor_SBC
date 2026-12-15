import unittest

from hold_sip import joint_window, NANOSECONDS
from routed_calibration import auto_userspace_carries_rtp, command


class HoldTopologyTest(unittest.TestCase):
    def test_inverted_roles_keep_physical_host_locks(self):
        sbc, _ = command("sbc", "0" * 12, b"index", (10, 30), "lightsail")
        generator, _ = command("generator", "0" * 12, None, (10, 30), "hostinger")
        self.assertEqual(sbc[-2], "luminor-sbc-lab")
        self.assertIn("sudo -n systemd-run", sbc[-1])
        self.assertIn("aws-suite.lock", sbc[-1])
        self.assertEqual(generator[-2], "luminor-hostinger-vps")
        self.assertIn("/run/luminor-p7-native.lock", generator[-1])
        self.assertNotIn("sudo -n", generator[-1])

    def test_lightsail_refuses_sbc_without_runtime(self):
        with self.assertRaises(ValueError):
            command("sbc", "0" * 12, None, (10, 30), "lightsail")

    def test_auto_requires_paired_sbc_and_short_load(self):
        for role, runtime, hold in (("generator", b"index", (10, 30)),
                                    ("sbc", None, (10, 30)), ("sbc", b"index", None)):
            with self.subTest(role=role, runtime=runtime, hold=hold), self.assertRaises(ValueError):
                command(role, "0" * 12, runtime, hold, "hostinger", "auto")
        for host in ("lightsail", "hostinger"):
            ssh, archive = command("sbc", "0" * 12, b"index", (10, 30), host, "auto")
            self.assertIn(f"hold {host} auto", ssh[-1])
            self.assertIn("read -r -t 45 payload", ssh[-1])
            self.assertNotIn(archive, ssh[-1])
            self.assertLess(len(ssh[-1]), 2_000)

    def test_auto_userspace_requires_udp_socket_traffic_in_both_directions(self):
        metrics = {"cobertura": {"intervalo_monotonico_s": 28},
                   "rede": {"udp_delta": {"InDatagrams": 28_000, "OutDatagrams": 28_000}}}
        self.assertTrue(auto_userspace_carries_rtp(metrics, 10))
        metrics["rede"]["udp_delta"]["InDatagrams"] = 0
        self.assertFalse(auto_userspace_carries_rtp(metrics, 10))

    def test_joint_window_uses_intersection(self):
        def span(start, end):
            return {"plateau_start_ns": start * NANOSECONDS, "plateau_end_ns": end * NANOSECONDS}
        result = joint_window(span(0, 80), span(10, 73), 60)
        self.assertEqual(result["window_start_ns"], 11_500_000_000)
        with self.assertRaises(ValueError):
            joint_window(span(0, 70), span(15, 80), 60)


if __name__ == "__main__":
    unittest.main()
