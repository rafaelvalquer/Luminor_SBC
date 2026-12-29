import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from capacity_media import transcode_metrics, verify_flow_bindings


class CapacityMediaTest(unittest.TestCase):
    def test_transcode_tail_distinguishes_egress_gap_from_other_direction(self):
        from transcode_tail import summarize_tail

        forward = [(1, 160, 9, 3.01, 3.015), (2, 320, 9, 3.03, 3.085)]
        reverse = [(1, 160, 8, 3.019, 3.024), (2, 320, 8, 3.039, 3.044),
                   (3, 480, 8, 3.059, 3.064), (4, 640, 8, 3.079, 3.084)]
        result = summarize_tail([{"caller": ("caller", 21000)}],
                                {(0, "forward"): forward, (0, "reverse"): reverse}, {0}, (3.0, 3.1))
        self.assertEqual(result["forward"]["late_packets"], 1)
        self.assertEqual(result["forward"]["late_packets_after_ingress_gap_ge_40_ms"], 0)
        self.assertEqual(result["reverse"]["late_packets"], 0)
        self.assertEqual(result["egress_gaps"]["forward"]["other_direction_egress_in_gap"], 4)
        self.assertEqual(result["egress_gaps"]["forward"]["pending_at_midpoint"], 1)
        self.assertEqual(result["egress_gaps"]["both"]["gap_ms"], 20.0)

    def test_transcode_validates_all_four_legs_and_measures_identity_matched_delay(self):
        caller, callee, sbc = "192.168.56.10", "192.168.56.30", "192.168.56.20"
        session = {"caller": (caller, 21000), "callee": (callee, 23000),
                   "offer": (sbc, 32000), "answer": (sbc, 32002), "offered": 1, "answered": 2,
                   "deleted": 5, "closed": 6, "ng_port": 22250}

        def packet(pt, seq, ssrc, offset=0):
            return struct.pack("!BBHII", 128, pt, seq, seq * 160 + offset, ssrc) + bytes(160 if pt == 8 else 20)

        frames = []
        for seq in range(75):
            at = 2.75 + seq * 0.02
            pcma_in, g729_out = packet(8, seq, 11), packet(18, seq, 11, 80)
            g729_in, pcma_out = packet(18, seq, 12), packet(8, seq, 12)
            frames.extend(((at, (caller, sbc, 21000, 32002, pcma_in, 200), 1),
                           (at, (callee, sbc, 23000, 32000, g729_in, 60), 1),
                           (at + 0.003, (sbc, callee, 32000, 23000, g729_out, 60), 1),
                           (at + 0.006, (sbc, caller, 32002, 21000, pcma_out, 200), 1)))
        with (patch("capacity_media._iter_pcap", return_value=frames) as read,
              patch("capacity_media._ipv4_udp", side_effect=lambda raw, _: raw)):
            def replay():
                return verify_flow_bindings(Path("capture.pcap"), [session], peer_payload_type=18, window=(3, 4))

            proof = replay()
            self.assertEqual(proof["delay_p99_ms"], {"forward": 3.0, "reverse": 6.0})
            self.assertEqual(proof["matched_dialogues_by_peer"], {caller: 1, callee: 1})
            useful = 4 * 30
            for index in range(useful, useful + 4):
                with self.subTest(leg=index - useful):
                    modified = frames.copy()
                    at, raw, kind = modified[index]
                    data = raw[4]
                    wrong = packet(18 if data[1] == 8 else 8, 30, 11)
                    modified[index] = (at, (*raw[:4], wrong, raw[5]), kind)
                    read.return_value = modified
                    with self.assertRaisesRegex(ValueError, "perna negociada"):
                        replay()
            read.return_value = frames[:useful + 2] + frames[useful + 3:]
            with self.assertRaisesRegex(ValueError, "sem identidade correspondente"):
                replay()
            read.return_value = [item for item in frames if item[1][4][11] != 12]
            with self.assertRaisesRegex(ValueError, "bidirecionais nos diálogos"):
                replay()

    def test_transcode_drain_inside_recorte_preserves_pair_gate_and_excludes_partial_dialogue(self):
        sessions = [
            {"caller": ("a", 1), "callee": ("b", 2), "answered": 0, "deleted": 5},
            {"caller": ("a", 3), "callee": ("b", 4), "answered": 0, "deleted": 3.1},
        ]
        forward = ("a", "forward", 5, 800, 11)
        reverse = ("a", "reverse", 6, 960, 12)
        draining = ("a", "forward", 7, 1120, 13)
        ingress = {forward: (0, 3.04), reverse: (0, 3.05), draining: (1, 3.01)}
        egress = {forward: (0, 3.06), reverse: (0, 3.07), draining: (1, 3.03)}
        proof = transcode_metrics(sessions, ingress, egress, ingress.keys() & egress.keys(), (3, 4))
        self.assertEqual(proof["matched_dialogues_by_peer"], {"a": 1, "b": 1})
        self.assertEqual(proof["delay_samples_by_direction"], {"forward": 2, "reverse": 1})
        del egress[draining]
        with self.assertRaisesRegex(ValueError, "sem identidade correspondente"):
            transcode_metrics(sessions, ingress, egress, ingress.keys() & egress.keys(), (3, 4))

    def test_guard_keeps_egress_past_the_logical_edge_and_rejects_truncated_capture(self):
        caller, callee, sbc = "192.168.56.10", "192.168.56.30", "192.168.56.20"
        session = {"caller": (caller, 21000), "callee": (callee, 23000),
                   "offer": (sbc, 32000), "answer": (sbc, 32002),
                   "offered": 1, "answered": 2, "deleted": 5, "closed": 6, "ng_port": 22250}
        frames = []
        for seq, (sent, seen) in enumerate(((2.8, 2.801), (3.999, 4.002), (4.2, 4.201))):
            data = bytes((128, 8)) + seq.to_bytes(2, "big") + bytes(168)
            frames.extend(((sent, (caller, sbc, 21000, 32002, data, 200), 1),
                           (seen, (sbc, callee, 32000, 23000, data, 200), 1)))
        with (patch("capacity_media._iter_pcap", return_value=frames) as read,
              patch("capacity_media._ipv4_udp", side_effect=lambda raw, _: raw)):
            report = verify_flow_bindings(Path("capture.pcap"), [session], window=(3.0, 4.0))
            self.assertEqual(report["same_dialogue_pairs"], 1)
            read.return_value = frames[:-2]
            with self.assertRaisesRegex(ValueError, "margem RTP observada"):
                verify_flow_bindings(Path("capture.pcap"), [session], window=(3.0, 4.0))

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
