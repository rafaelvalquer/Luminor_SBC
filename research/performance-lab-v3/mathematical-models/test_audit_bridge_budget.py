import unittest

from audit_bridge_budget import aligned_packets


class BridgeBudgetTest(unittest.TestCase):
    def test_ng_counter_must_cover_the_complete_cpu_window(self):
        engine = {"comm": "rtpengine", "pid": 10, "start_ticks": 100}
        samples = [{"processes": [engine], "ng": {"total": {"relayedpackets": n}}} for n in (10, 20, 30)]
        self.assertEqual(aligned_packets(samples, (10, 100)), (10, 30))
        del samples[0]["ng"]
        with self.assertRaisesRegex(ValueError, "Contador NG ausente"):
            aligned_packets(samples, (10, 100))

    def test_counter_reset_or_replaced_process_invalidates_the_cost(self):
        engine = {"comm": "rtpengine", "pid": 10, "start_ticks": 100}
        samples = [{"processes": [engine], "ng": {"total": {"relayedpackets": n}}} for n in (10, 5, 30)]
        with self.assertRaisesRegex(ValueError, "sem avanço válido"):
            aligned_packets(samples, (10, 100))
        samples[1]["processes"] = [{**engine, "start_ticks": 101}]
        with self.assertRaisesRegex(ValueError, "Identidade RTPengine"):
            aligned_packets(samples, (10, 100))
