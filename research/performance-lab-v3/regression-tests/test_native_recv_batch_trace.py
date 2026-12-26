from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native-rtp"))
from verify_recv_batch import OwnershipError, syscall_histogram


class NativeRecvTraceTest(unittest.TestCase):
    ports = (30000, 30002, 30004, 30006)

    def verify_trace(self, lines, active):
        with TemporaryDirectory() as temporary:
            output = Path(temporary)
            (output / "syscall.1").write_text("\n".join(lines), encoding="utf-8")
            return syscall_histogram(output, active, self.ports)

    def batches(self):
        return [f"recvmmsg(3<UDP:[127.0.0.1:{port}]>, [...], 7, MSG_DONTWAIT, NULL) = 6"
                for port, repetitions in zip(self.ports, (2, 2, 3, 3), strict=True) for _ in range(repetitions)]

    def test_requires_residual_budget_after_positive_batch(self):
        lines = self.batches()
        with self.assertRaisesRegex(OwnershipError, "tentativa residual"):
            self.verify_trace(lines, True)
        lines.append("recvmmsg(3<UDP:[127.0.0.1:30000]>, 0xff, 1, MSG_DONTWAIT, NULL) = -1 EAGAIN")
        self.assertEqual(self.verify_trace(lines, True)["recvmmsg_positive"], {6: 10})

    def test_off_rejects_failed_batched_syscall(self):
        lines = ["recvmmsg(3<UDP:[127.0.0.1:30000]>, 0xff, 7, MSG_DONTWAIT, NULL) = -1 EAGAIN"]
        with self.assertRaisesRegex(OwnershipError, "Modo desligado"):
            self.verify_trace(lines, False)

    def test_receive_totals_are_reconciled_per_port(self):
        lines = self.batches()
        lines[0] = lines[0].replace(":30000", ":30002")
        with self.assertRaisesRegex(OwnershipError, "quatro portas"):
            self.verify_trace(lines, True)


if __name__ == "__main__":
    unittest.main()
