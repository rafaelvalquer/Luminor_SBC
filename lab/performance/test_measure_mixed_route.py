import unittest

from measure_mixed_route import correlate, endpoint


class RouteLatencyTest(unittest.TestCase):
    def setUp(self):
        self.bridge = ("192.168.57.10", 10000)
        self.transcode = ("192.168.57.11", 10000)
        self.bridge_out = ("192.168.57.20", 20000)
        self.transcode_out = ("192.168.57.20", 22000)
        self.ingress = {self.bridge: (self.bridge[0], 0), self.transcode: (self.transcode[0], 100)}
        self.egress = {self.bridge_out: [("192.168.57.30", 1000000)],
                       self.transcode_out: [("192.168.57.31", 3000100)]}
        self.offers = {self.bridge: (self.bridge_out, 100, 800000),
                       self.transcode: (self.transcode_out, 200, 1000000)}
        self.expected = {"bridge": 1, "transcode": 1}

    def test_uses_ng_mapping_and_full_call_counts(self):
        result, stages = correlate(self.ingress, self.egress, self.offers, self.expected)
        self.assertEqual(result["total"]["p99_ms"], 3)
        self.assertEqual(result["bridge"]["p99_ms"], 1)
        self.assertEqual(result["total"]["samples"], 2)
        self.assertEqual(stages["total"]["percentiles"]["offer_to_ng_response"]["p99_ms"], .9998)
        self.assertEqual(stages["total"]["tail_1pct"]["largest_interval"]["ng_response_to_egress"], 1)

    def test_rejects_ambiguous_mapping_and_invalid_order(self):
        self.offers[self.transcode] = (self.bridge_out, 200, 900000)
        with self.assertRaisesRegex(ValueError, "egress SDP endpoints differ"):
            correlate(self.ingress, self.egress, self.offers, self.expected)
        self.offers[self.transcode] = (self.transcode_out, 200, 4000000)
        with self.assertRaisesRegex(ValueError, "chronology"):
            correlate(self.ingress, self.egress, self.offers, self.expected)

    def test_reused_relay_endpoint_needs_a_unique_order(self):
        self.egress[self.bridge_out].extend(self.egress.pop(self.transcode_out))
        self.offers[self.transcode] = (self.bridge_out, 2000000, 2100000)
        self.assertEqual(correlate(self.ingress, self.egress, self.offers, self.expected)[0]["total"]["samples"], 2)
        self.offers[self.transcode] = (self.bridge_out, 500000, 2100000)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            correlate(self.ingress, self.egress, self.offers, self.expected)

    def test_requires_one_audio_endpoint(self):
        sdp = "v=0\r\nc=IN IP4 192.168.57.10\r\nm=audio 10000 RTP/AVP 8\r\n"
        self.assertEqual(endpoint(sdp), self.bridge)
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            endpoint(sdp + "m=audio 10002 RTP/AVP 8\r\n")


if __name__ == "__main__":
    unittest.main()
