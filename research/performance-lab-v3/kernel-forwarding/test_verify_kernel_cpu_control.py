import unittest
from unittest.mock import patch

from verify_kernel_cpu_control import CPU_FIELDS, cost, wait_for_packets


class KernelCpuControlTest(unittest.TestCase):
    def test_guest_busy_includes_irq_and_excludes_idle_wait_and_steal(self):
        before = {"process_start_ticks": 1, "process_ticks": 100, "guest_ticks": dict.fromkeys(CPU_FIELDS, 0)}
        after = {"process_start_ticks": 1, "process_ticks": 110,
                 "guest_ticks": dict(zip(CPU_FIELDS, (10, 0, 5, 40, 3, 1, 4, 2), strict=True))}
        result = cost(before, after, 100, 1000)
        self.assertEqual(result["guest_busy_ticks"], 20)
        self.assertEqual(result["guest_busy_us_per_packet"], 200)
        self.assertEqual(result["process_us_per_packet"], 100)
        after["process_start_ticks"] = 2
        with self.assertRaisesRegex(ValueError, "reiniciou"):
            cost(before, after, 100, 1000)

    def test_wait_for_kernel_counters_to_converge(self):
        early = {"relayedpackets_user": 12, "relayedpackets_kernel": 80, "relayedpacketerrors": 0}
        ready = {**early, "relayedpackets_kernel": 88}
        with (patch("verify_kernel_cpu_control.counters", side_effect=[early, ready]),
              patch("verify_kernel_cpu_control.time.sleep") as wait):
            self.assertEqual(wait_for_packets(None, 100), ready)
            wait.assert_called_once_with(0.1)
