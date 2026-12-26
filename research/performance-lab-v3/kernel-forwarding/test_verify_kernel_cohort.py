from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from verify_additional_media import INSTANCES, kernel_counts_for_calls
from verify_kernel_cohort import PCMA, snapshot


class KernelCohortTest(unittest.TestCase):
    def call(self, name, first):
        return SimpleNamespace(instance=INSTANCES[0], call_id=name, endpoints=(
            (("127.0.0.1", first), ("127.0.0.1", first + 1)),
            (("127.0.0.1", first + 2), ("127.0.0.1", first + 3)),
        ))

    def table(self, ports, packets=20):
        return "".join(f"local inet4 127.0.0.1:{port}\nRTP payload type 8: 3200 bytes, {packets} packets\n"
                       for port in ports)

    def test_survivor_table_rejects_a_port_from_a_deleted_call(self):
        retired, live = self.call("retired", 30000), self.call("live", 30004)
        initial = self.table([30000, 30002, 30004, 30006])
        self.assertEqual(len(kernel_counts_for_calls(initial, [retired, live], PCMA)), 4)
        with self.assertRaisesRegex(ValueError, "sessões negociadas"):
            kernel_counts_for_calls(initial, [live], PCMA)
        self.assertEqual(kernel_counts_for_calls(self.table([30004, 30006]), [live], PCMA),
                         {30004: 20, 30006: 20})

    def test_cohort_snapshot_rejects_ng_and_kernel_count_divergence(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            table = root / "kernel-list"
            table.write_text(self.table([30000, 30002]), encoding="utf-8")
            instance = SimpleNamespace(name="reference", first=30000, last=30099, kernel_list=table)
            call = self.call("active", 30000)
            call.instance = instance
            streams = [{"rtp": True, "local_port": port, "packets": 19, "kernelized": True, "errors": 0}
                       for port in (30000, 30002)]
            with (patch("verify_kernel_cohort.calls_on", return_value=["active"]),
                  patch("verify_kernel_cohort.ng", return_value={}),
                  patch("verify_kernel_cohort.summarize_session", return_value={"streams": streams})):
                with self.assertRaisesRegex(RuntimeError, "RTP NG divergente"):
                    snapshot(root, "active", instance, [call], 20)
