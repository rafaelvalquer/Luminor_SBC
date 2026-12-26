from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from snapshot_network import UDP, collect, compare, parse_softirqs, parse_softnet, parse_udp, write_report


BOOT = "2b087d1e-f1ac-4339-a609-4a043465b9e0"
IFACES = [(1, "lo"), (3, "sbcv")]


class FakeSystem(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.proc = self.root / "proc"
        self.sys = self.root / "sys"
        (self.proc / "net").mkdir(parents=True)
        (self.proc / "sys/kernel/random").mkdir(parents=True)
        (self.sys / "devices/system/cpu").mkdir(parents=True)
        self.put("proc/sys/kernel/random/boot_id", BOOT + "\n")
        self.put("sys/devices/system/cpu/online", "0,2\n")

    def put(self, name, content):
        (self.root / name).write_text(content, encoding="ascii")

    def data(self, increment=0):
        self.put("proc/net/snmp", (
            "Ip: dummy\nIp: 10\nUdp: " + " ".join(UDP) + "\nUdp: "
            + " ".join(str(v + increment) for v in (301, 0, 2, 450, 2, 0, 0, 10, 0))
            + "\nUdpLite: InDatagrams\nUdpLite: 813\n"
        ))
        self.put("proc/net/dev", (
            "Inter-|   Receive                                                |  Transmit\n"
            " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
            "    lo: 18001 100 0 0 0 0 0 0 18001 100 0 0 0 0 0 0\n"
            f"  sbcv: {6000 + increment} {90 + increment} 0 0 0 0 0 0 7000 110 0 0 0 0 0 0\n"
        ))
        self.put("proc/softirqs", (
            "                  CPU0 CPU1 CPU2\n"
            f"       NET_TX: {5 + increment} 0 6\n"
            f"       NET_RX: 6 0 {7 + increment}\n"
            "       IRQPOLL: 1 0 1\n"
        ))
        self.put("proc/net/softnet_stat", (
            f"{10 + increment:08x} 00000002 00000003 " + "00000000 " * 10 + "00000000 00000000\n"
            "00000010 00000010 000000aa " + "00000000 " * 9 + "00000002 00000000 00000000\n"
        ))

    def snapshot(self, start=100_000_000_000, *, device="sbcv", if_names=lambda: IFACES, expect=None):
        values = iter((start, start + 2_000_000))
        return collect(device, "veth", expected_ifindex=expect, proc=self.proc, sysfs=self.sys, if_names=if_names,
                       readlink=lambda p: {"net": "net:[123]", "time": "time:[124]"}[p.name],
                       release=lambda: "6.12.118-test", mono_ns=lambda: next(values))

    def pair(self):
        self.data()
        before = self.snapshot()
        self.data(5)
        after = self.snapshot(110_000_000_000)
        return before, after

    def test_collect_and_compare_scoped_groups(self):
        before, after = self.pair()
        result = compare(before, after)
        self.assertEqual(result["status"], "COMPARED")
        self.assertEqual(result["window_midpoint_seconds"], 10.0)
        self.assertEqual(result["device"], {"name": "sbcv", "ifindex": 3, "declared_kind": "veth"})
        metrics = result["metrics"]
        self.assertEqual(metrics["udp"]["delta"]["RcvbufErrors"], 5)
        self.assertEqual(metrics["udp"]["scope"], "network_namespace")
        self.assertEqual(metrics["netdev"]["delta"]["rx_packets"], 5)
        self.assertEqual(metrics["netdev"]["scope"], "interface")
        self.assertEqual(metrics["softirq"]["delta"]["cpu2.NET_RX"], 5)
        self.assertEqual(metrics["softirq"]["delta"]["cpu1.NET_RX"], 0)
        self.assertEqual(metrics["softnet"]["delta"]["cpu0.processed"], 5)
        self.assertEqual(metrics["softnet"]["scope"], "kernel")
        self.assertNotIn("cpu1.processed", metrics["softnet"]["delta"])

    def test_unavailable_and_missing_fields_do_not_become_zeros(self):
        self.data()
        before = self.snapshot()
        self.put("proc/net/snmp", "Udp: InDatagrams OutDatagrams\nUdp: 306 455\n")
        (self.proc / "softirqs").unlink()
        after = self.snapshot(110_000_000_000)
        self.assertEqual(after["metrics"]["softirq"]["reason"], "ABSENT")
        result = compare(before, after)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["metrics"]["udp"]["delta"], {"InDatagrams": 5, "OutDatagrams": 5})
        self.assertIn("RcvbufErrors", result["metrics"]["udp"]["missing"])
        self.assertNotIn("delta", result["metrics"]["softirq"])

    def test_decreasing_counter_invalidates_group_only(self):
        before, after = self.pair()
        after["metrics"]["softnet"]["values"]["cpu2.time_squeeze"] = 1
        result = compare(before, after)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["metrics"]["softnet"]["reason"], "RESET_OR_WRAP")
        self.assertEqual(result["metrics"]["softnet"]["decreasing"], ["cpu2.time_squeeze"])
        self.assertEqual(result["metrics"]["udp"]["status"], "OK")

    def test_window_rejects_other_boot_namespace_time_or_interfaces(self):
        before, after = self.pair()
        changes = [
            ("context", "boot_id", "441791ba-23f7-4c18-9fb9-bee69c412632", "KERNEL_OR_NAMESPACE_CHANGED"),
            ("context", "netns", "net:[777]", "KERNEL_OR_NAMESPACE_CHANGED"),
            ("context", "timens", "time:[777]", "KERNEL_OR_NAMESPACE_CHANGED"),
            ("device", "declared_kind", "virtio-net", "DEVICE_CHANGED"),
            ("interfaces", "added", 9, "INTERFACE_INVENTORY_CHANGED"),
        ]
        for section, key, value, reason in changes:
            with self.subTest(key=key):
                different = deepcopy(after)
                different[section][key] = value
                self.assertEqual(compare(before, different)["reason"], reason)
        different = deepcopy(after)
        different["device"]["ifindex"] = different["interfaces"]["sbcv"] = 9
        self.assertEqual(compare(before, different)["reason"], "DEVICE_CHANGED")

    def test_reverse_and_overlapping_windows_are_incomparable(self):
        before, after = self.pair()
        self.assertEqual(compare(after, before)["reason"], "WINDOWS_OVERLAP_OR_OUT_OF_ORDER")
        after["monotonic_start_ns"] = before["monotonic_end_ns"]
        self.assertEqual(compare(before, after)["reason"], "WINDOWS_OVERLAP_OR_OUT_OF_ORDER")

    def test_cpu_change_invalidates_global_counters(self):
        before, after = self.pair()
        after["cpu_online"] = [0, 1, 2]
        result = compare(before, after)
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(result["metrics"]["softirq"]["reason"], "CPU_ONLINE_UNVERIFIED_OR_CHANGED")
        self.assertEqual(result["metrics"]["softnet"]["reason"], "CPU_ONLINE_UNVERIFIED_OR_CHANGED")
        self.assertEqual(result["metrics"]["netdev"]["status"], "OK")

    def test_device_and_inventory_are_checked_on_both_sides(self):
        self.data()
        with self.assertRaisesRegex(ValueError, "dispositivo ausente"):
            self.snapshot(device="missing")
        with self.assertRaisesRegex(ValueError, "ifindex.*divergente"):
            self.snapshot(expect=4)
        different = iter((IFACES, [(1, "lo"), (4, "sbcv")]))
        with self.assertRaisesRegex(ValueError, "interfaces mudaram"):
            self.snapshot(if_names=lambda: next(different))

    def test_import_rejects_missing_fields_without_coverage(self):
        before, after = self.pair()
        del after["metrics"]["udp"]["values"]["RcvbufErrors"]
        with self.assertRaisesRegex(ValueError, "cobertura"):
            compare(before, after)

    def test_exclusive_output(self):
        target = self.root / "report.json"
        write_report(target, {"status": "first"})
        with self.assertRaises(FileExistsError):
            write_report(target, {"status": "second"})
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"status": "first"})

    def test_parsers_fail_closed_for_malformed_or_ambiguous_rows(self):
        with self.assertRaises(ValueError):
            parse_udp("Udp: InDatagrams InDatagrams\nUdp: 1 2\n")
        with self.assertRaises(ValueError):
            parse_udp("Udp: InDatagrams\nUdp: -1\n")
        with self.assertRaises(ValueError):
            parse_softirqs("CPU0 CPU2\nNET_RX: 0\n")
        row = "00000001 " + "00000000 " * 12
        with self.assertRaises(ValueError):
            parse_softnet(row, [2])


if __name__ == "__main__":
    unittest.main()
