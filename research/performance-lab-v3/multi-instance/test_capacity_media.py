import unittest
from pathlib import Path
from unittest.mock import patch

from capacity_media import verify_flow_bindings


class CapacityMediaTest(unittest.TestCase):
    def test_checks_daemon_tuple_and_dialogue_lifetime(self):
        session = {
            "caller": ("192.168.56.10", 21000), "callee": ("192.168.56.30", 23000),
            "offer": ("192.168.56.20", 32000), "answer": ("192.168.56.20", 32002),
            "offered": 1, "answered": 2, "deleted": 5, "closed": 6, "ng_port": 22250,
        }
        data = bytes((128, 8)) + b"\0" * 170
        path = Path("capture.pcap")
        with patch("capacity_media._ipv4_udp", return_value=(
                "192.168.56.20", "192.168.56.30", 32000, 23000, data, 172)) as decode:
            with patch("capacity_media._iter_pcap", return_value=[(4, b"", 1)]) as read:
                self.assertEqual(verify_flow_bindings(path, [session]),
                                 {"packets_by_ng_port": {22250: 1}, "checked_packets": 1,
                                  "same_dialogue_pairs": 0})
                read.return_value = [(5.1, b"", 1)]
                with self.assertRaisesRegex(ValueError, "vigência"):
                    verify_flow_bindings(path, [session])
                read.return_value = [(4, b"", 1)]
                decode.return_value = ("192.168.56.20", "192.168.56.30", 32160, 23000, data, 172)
                with self.assertRaisesRegex(ValueError, "tuplas SDP"):
                    verify_flow_bindings(path, [session])

    def test_rejects_rtp_crossed_between_dialogues_in_the_same_shard(self):
        caller, callee, sbc = "192.168.56.10", "192.168.56.30", "192.168.56.20"
        sessions = [
            {"caller": (caller, 21000 + 2 * index), "callee": (callee, 23000 + 2 * index),
             "offer": (sbc, 32000 + 4 * index), "answer": (sbc, 32002 + 4 * index),
             "offered": 1, "answered": 2, "deleted": 5, "closed": 6, "ng_port": 22250}
            for index in range(2)
        ]
        data = bytes((128, 8)) + b"\0" * 170
        frames = [(3, b"", 1), (3.01, b"", 1)]
        packets = [(caller, sbc, 21000, 32002, data, 172),
                   (sbc, callee, 32004, 23002, data, 172)]
        with (patch("capacity_media._iter_pcap", return_value=frames),
              patch("capacity_media._ipv4_udp", side_effect=packets)):
            with self.assertRaisesRegex(ValueError, "diálogos diferentes"):
                verify_flow_bindings(Path("capture.pcap"), sessions)
