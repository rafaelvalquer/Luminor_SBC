import unittest
from unittest.mock import patch

from analyze_ng_capture import ng_commands


class NgCaptureTests(unittest.TestCase):
    def audit(self, frames, ports, **kwargs):
        with patch("analyze_ng_capture._iter_pcap", return_value=frames), patch(
            "analyze_ng_capture._ipv4_udp", side_effect=lambda frame, _: frame,
        ):
            return ng_commands(None, f"{len(frames)} packets captured\n0 packets dropped by kernel\n", ports, **kwargs)

    def test_cookies_are_independent_on_each_server_socket(self):
        host, client = "127.0.0.1", 49100
        frames = [
            (1.0, (host, host, client, 22250, b"same d7:command4:pinge", 0), 1),
            (1.1, (host, host, client, 22251, b"same d7:command4:liste", 0), 1),
            (1.2, (host, host, 22251, client, b"same d6:result2:oke", 0), 1),
            (1.3, (host, host, 22250, client, b"same d6:result4:ponge", 0), 1),
        ]
        report = self.audit(frames, (22250, 22251))
        self.assertEqual(report["orphan_reply_cookies"], 0)
        self.assertEqual(report["per_port"]["22250"]["commands"]["ping"]["pong"], 1)
        self.assertEqual(report["per_port"]["22251"]["commands"]["list"]["ok"], 1)
        self.assertEqual(report["commands"]["ping"]["reply_delay_ms"]["p99"], 300)

    def test_wrong_server_reply_does_not_satisfy_request(self):
        host, client = "127.0.0.1", 49100
        frames = [
            (1.0, (host, host, client, 22250, b"same d7:command4:pinge", 0), 1),
            (1.1, (host, host, 22251, client, b"same d6:result4:ponge", 0), 1),
        ]
        report = self.audit(frames, (22250, 22251))
        self.assertEqual(report["orphan_reply_cookies"], 1)
        self.assertEqual(report["commands"]["ping"]["no_reply"], 1)
        self.assertEqual(report["first_unanswered"][0]["ng_port"], 22250)

    def test_legacy_single_port_keeps_report_shape(self):
        host = "127.0.0.1"
        frame = (host, host, 49100, 2223, b"old d7:command4:pinge", 0)
        report = self.audit([(1.0, frame, 1)], (2223,))
        self.assertNotIn("per_port", report)
        self.assertEqual(report["first_unanswered"], [{"epoch": 1.0, "client_port": 49100, "command": "ping"}])

    def test_unanswered_window_counts_beyond_preview(self):
        host = "127.0.0.1"
        frames = [
            (float(index), (host, host, 49100, 2223, f"{index} d7:command4:pinge".encode(), 0), 1)
            for index in range(20)
        ]
        report = self.audit(frames, (2223,), window=(15.0, 17.0))
        self.assertEqual(report["first_unanswered"][-1]["epoch"], 9.0)
        self.assertEqual(report["unanswered_in_window"], 2)

if __name__ == "__main__":
    unittest.main()
