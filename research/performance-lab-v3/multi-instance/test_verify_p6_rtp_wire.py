from collections import Counter
from pathlib import Path
import unittest
from unittest.mock import patch

import verify_p6_rtp_wire as wire


class WireCaptureTest(unittest.TestCase):
    def test_rejects_nonzero_drops_with_trailing_zero(self):
        log = "248 packets captured\n10 packets dropped by kernel\n"
        with self.assertRaisesRegex(wire.OwnershipError, "vazia ou com descarte"):
            wire.capture_inventory(Path("unused.pcap"), log, Counter())

    def test_rejects_record_count_below_capture_log(self):
        log = "1 packets captured\n0 packets dropped by kernel\n"
        with patch.object(wire, "_iter_pcap", return_value=iter(())):
            with self.assertRaisesRegex(wire.OwnershipError, "divergem do log"):
                wire.capture_inventory(Path("unused.pcap"), log, Counter())


if __name__ == "__main__":
    unittest.main()
