import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from capture_sink import MIB, capture_sink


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
            self.assertEqual(sync.call_count, 2)
            self.assertEqual([call.args[1:3] for call in advise.call_args_list], [(0, MIB), (MIB, 4)])


if __name__ == "__main__":
    unittest.main()
