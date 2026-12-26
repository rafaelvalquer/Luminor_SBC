import math
import unittest

from audit_codec_audio import decode, longest_contiguous, tones
from media import _encode_cycle


class AudioTests(unittest.TestCase):
    def test_sequence_and_timestamp_wrap_preserve_continuity(self):
        packets = [((65535, (1 << 32) - 160, 9), b"a"), ((0, 0, 9), b"b"), ((2, 320, 9), b"c")]
        self.assertEqual(longest_contiguous(packets), [b"a", b"b"])

    def test_expected_tone_passes_and_other_direction_and_silence_fail(self):
        samples = decode("PCMA", _encode_cycle("PCMA", 440) * 16)
        self.assertEqual(tones(samples, 440), (2, 2))
        self.assertEqual(tones(samples, 880), (2, 0))
        self.assertEqual(tones([0] * 3200, 440), (2, 0))

    def test_trailing_partial_window_is_excluded(self):
        samples = [int(4000 * math.sin(math.tau * 880 * n / 8000)) for n in range(1700)]
        self.assertEqual(tones(samples, 880), (1, 1))
