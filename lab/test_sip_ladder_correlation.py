import unittest

from sip_ladder_correlation import canonical_identity


class SIPLadderCorrelationTest(unittest.TestCase):
    def setUp(self):
        self.identity = b"node:" + b"a" * 32 + b":" + b"b" * 64

    def test_generations_preserve_identity_and_canonical_size(self):
        for suffix in (b"", b":b1:192.168.56.20:1", b":b1:192.168.56.21:7",
                       b":b2:u192.0.2.20/5062,t192.0.2.21/5072,s192.0.2.22/5061"):
            with self.subTest(suffix=suffix):
                self.assertEqual(canonical_identity(self.identity + suffix, 32768 + len(suffix)),
                                 self.identity.decode("ascii"))
                with self.assertRaises(AssertionError):
                    canonical_identity(self.identity + suffix, 32769 + len(suffix))

    def test_bad_context_is_rejected(self):
        for suffix in (b":b2:192.168.56.20:1", b":b1:0.0.0.0:1", b":b1:192.168.56.20:8",
                       b":b1:192.168.056.20:1", b":b1:192.168.56.20:1:extra",
                       b":b2:u192.0.2.20/05062", b":b2:u192.0.2.20/5062,u192.0.2.20/5062"):
            with self.subTest(suffix=suffix), self.assertRaises((AssertionError, ValueError)):
                canonical_identity(self.identity + suffix, 256)
