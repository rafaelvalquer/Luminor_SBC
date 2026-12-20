import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from capture_sink import MIB, capture_sink
from routed_resource import effective_memory_limit


class CaptureSinkTest(unittest.TestCase):
    def test_preserves_bytes_and_releases_only_synchronized_ranges(self):
        payload = bytes(range(256)) * (MIB // 256) + b"tail"
        with tempfile.TemporaryDirectory() as directory, \
                patch("capture_sink.os.fdatasync", create=True) as sync, \
                patch("capture_sink.os.posix_fadvise", create=True) as advise, \
                patch("capture_sink.os.POSIX_FADV_DONTNEED", 4, create=True):
            path = Path(directory) / "capture.pcap"
            result = capture_sink(io.BytesIO(payload), path, run_bytes=MIB)
            self.assertEqual(path.read_bytes(), payload)
            self.assertEqual(result["bytes"], len(payload))
            self.assertEqual(result["sincronizacoes"], 2)
            self.assertEqual(result["limite_lotes_pendentes"], 8)
            self.assertEqual(sync.call_count, 2)
            self.assertEqual([call.args[1:3] for call in advise.call_args_list], [(0, MIB), (MIB, 4)])


    def test_failed_sync_cannot_report_a_persisted_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "capture-in-ram.pcap"
            source.write_bytes(b"original")
            partial = Path(directory) / "capture.pcap.tmp"
            with source.open("rb") as stream, patch("capture_sink.sync_range", side_effect=OSError("sync")):
                with self.assertRaisesRegex(OSError, "sync"):
                    capture_sink(stream, partial)
            self.assertEqual(source.read_bytes(), b"original")
            self.assertFalse((Path(directory) / "capture.pcap").exists())

    def test_effective_queue_budget_respects_tightest_cgroup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            leaf = root / "lab" / "benchmark"
            leaf.mkdir(parents=True)
            (root / "memory.max").write_text("max", encoding="ascii")
            (leaf.parent / "memory.max").write_text(str(2 * 1024**3), encoding="ascii")
            (leaf / "memory.max").write_text(str(3 * 1024**3), encoding="ascii")
            self.assertEqual(effective_memory_limit("/lab/benchmark", root), 2 * 1024**3)

    def test_wider_queue_records_identical_bytes(self):
        payload = b"test" * 18
        with tempfile.TemporaryDirectory() as directory, \
                patch("capture_sink.sync_range", return_value=123):
            path = Path(directory) / "capture.pcap"
            result = capture_sink(io.BytesIO(payload), path, queue_batches=16)
            self.assertEqual(result["limite_lotes_pendentes"], 16)
            self.assertEqual(path.read_bytes(), payload)
            with self.assertRaisesRegex(ValueError, "dezesseis"):
                capture_sink(io.BytesIO(payload), path, queue_batches=17)


if __name__ == "__main__":
    unittest.main()
