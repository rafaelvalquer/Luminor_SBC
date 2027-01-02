import unittest
from unittest.mock import patch

from verify_kernel_cpu_control import CPU_FIELDS, cost, distribution, parse_cpu_ticks, parse_network_softirqs, wait_for_packets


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

    def test_per_cpu_fields_exclude_guest_duplicate_and_count_network_softirqs(self):
        total, cpus = parse_cpu_ticks(["cpu 100 0 20 80 0 1 2 3 8 0", "cpu0 100 0 20 80 0 1 2 3 8 0", "intr 12"])
        self.assertEqual(total, cpus["cpu0"])
        self.assertEqual(set(total), set(CPU_FIELDS))
        irqs = parse_network_softirqs(iter(["CPU0 CPU1", "NET_TX: 4 5", "NET_RX: 7 8", "RCU: 20 21"]))
        self.assertEqual(irqs, {"NET_TX": {"cpu0": 4, "cpu1": 5}, "NET_RX": {"cpu0": 7, "cpu1": 8}})
        with self.assertRaises(ValueError):
            parse_network_softirqs(iter(["CPU0 CPU1", "NET_TX: 4", "NET_RX: 7 8"]))

    def test_detects_changed_affinity_and_regressing_softirq_counter(self):
        before = {"process_affinity": [1], "generator_affinity": [0, 1],
                  "guest_ticks_per_cpu": {"cpu1": {"softirq": 9}},
                  "network_softirqs": {"NET_RX": {"cpu1": 20}}}
        after = {**before, "guest_ticks_per_cpu": {"cpu1": {"softirq": 10}},
                 "network_softirqs": {"NET_RX": {"cpu1": 24}}}
        result = distribution(before, after)
        self.assertEqual(result["affinity_overlap"], [1])
        self.assertEqual(result["network_softirq_events_delta"]["NET_RX"]["cpu1"], 4)
        with self.assertRaisesRegex(ValueError, "mudaram"):
            distribution(before, {**after, "process_affinity": [0]})
        with self.assertRaisesRegex(ValueError, "regrediu"):
            distribution(after, before)

    def test_wait_for_kernel_counters_to_converge(self):
        early = {"relayedpackets_user": 12, "relayedpackets_kernel": 80, "relayedpacketerrors": 0}
        ready = {**early, "relayedpackets_kernel": 88}
        with (patch("verify_kernel_cpu_control.counters", side_effect=[early, ready]),
              patch("verify_kernel_cpu_control.time.sleep") as wait):
            self.assertEqual(wait_for_packets(None, 100), ready)
            wait.assert_called_once_with(0.1)
