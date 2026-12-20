from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from hold_sip import SBC, UAC, UAS
from rc2_frame_latency import transit
from rc2_routed_media import legs


class Rc2FrameLatencyTest(unittest.TestCase):
    def setUp(self):
        self.flows = {
            (UAC, SBC, (21000, 20000)): ('g711_para_g729', 21000, False),
            (SBC, UAS, (20002, 22000)): ('g711_para_g729', 21000, True),
            (UAS, SBC, (22000, 20002)): ('g729_para_g711', 21000, False),
            (SBC, UAC, (20000, 21000)): ('g729_para_g711', 21000, True),
        }

    def measure(self, frames):
        with TemporaryDirectory() as target, patch('rc2_frame_latency.media_packets',
                                                   side_effect=lambda *args, **kwargs: iter(frames)):
            capture = Path(target) / 'hold.pcap'
            capture.touch()
            return transit(capture, legs('PCMA'), {}, self.flows,
                           calls=1, frames=2, start=0, end=100_000_000)

    def events(self, first_output_ns=2_000_000):
        rows = []
        epochs = (2**32 - 80, 12_100, 500, 2_500)
        for ((source, destination, ports), (_, _, output)), base in zip(self.flows.items(), epochs):
            for index in range(2):
                at = index * 20_000_000 + (first_output_ns if output else 1_000_000)
                rows.append((at, (source, destination), ports, index,
                             (base + index * 160) % 2**32, 10, b''))
        return sorted(rows)

    def test_independent_epochs_pair_by_sample_position_with_timestamp_wrap(self):
        report = self.measure(self.events())
        for result in report.values():
            self.assertEqual(result['quadros_pareados'], 2)
            self.assertEqual(result['quadros_na_janela'], 2)
            self.assertEqual(result['p99'], 1)

    def test_paired_duplicate_cannot_mask_missing_sample_position(self):
        first_position = [event for event in self.events() if event[3] == 0]
        repeated = sorted(first_position + [(at + 10_000_000, *rest) for at, *rest in first_position])
        with self.assertRaisesRegex(ValueError, 'já pareada'):
            self.measure(repeated)

    def test_noncausal_output_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'anterior'):
            self.measure(self.events(first_output_ns=500_000))


if __name__ == '__main__':
    unittest.main()
