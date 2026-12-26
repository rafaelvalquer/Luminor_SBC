import unittest

from audit_virtio_delete_drain import Direction, index_directions


class DeleteDrainAuditTest(unittest.TestCase):
    def test_matches_payload_and_uses_last_egress_for_quiet_interval(self):
        direction = Direction("forward", 0, 90_000, 90_500)
        for stream, times in ((direction.ingress, (10_000, 30_000)), (direction.egress, (11_000, 31_000))):
            stream.append(times[0], (65535, 2**32 - 160, 17), b"a" * 160)
            stream.append(times[1], (0, 0, 17), b"b" * 160)
        self.assertEqual(direction.report(2), {
            "direction": "forward", "call_id": "", "ingress_packets": 2, "egress_packets": 2,
            "last_media_to_delete_us": 59_000, "ingress_span_us": 20_000,
            "continuous_media": True, "full_media_matched": True,
        })

    def test_counts_alone_do_not_verify_payload(self):
        direction = Direction("reverse", 0, 90_000, 90_500)
        direction.ingress.append(10_000, (3, 0, 17), b"a" * 160)
        direction.egress.append(11_000, (3, 0, 17), b"b" * 160)
        self.assertFalse(direction.report(1)["full_media_matched"])

    def test_wrong_source_fails_even_when_ingress_and_egress_match(self):
        direction = Direction("forward", 0, 90_000, 90_500)
        direction.ingress.source_frames = direction.egress.source_frames = (b"a" * 160, b"b" * 160)
        for stream in (direction.ingress, direction.egress):
            stream.append(10_000, (1, 0, 17), b"a" * 160)
            stream.append(30_000, (2, 160, 17), b"c" * 160)
        report = direction.report(2)
        self.assertTrue(report["full_media_matched"])
        self.assertFalse(report["source_matched"])
        self.assertEqual(report["first_ingress_source_mismatch"], 1)
        self.assertEqual(report["egress_source_mismatches"], 1)

    def test_missing_tail_at_both_ends_fails_source_inventory(self):
        direction = Direction("reverse", 0, 90_000, 90_500)
        direction.ingress.source_frames = direction.egress.source_frames = (b"a" * 160, b"b" * 160)
        for stream in (direction.ingress, direction.egress):
            stream.append(10_000, (1, 0, 17), b"a" * 160)
        self.assertFalse(direction.report(2)["source_matched"])

    def test_continuity_detects_equal_traces_with_a_missing_frame(self):
        direction = Direction("forward", 0, 90_000, 90_500)
        for stream in (direction.ingress, direction.egress):
            stream.append(10_000, (1, 0, 17), b"a" * 160)
            stream.append(50_000, (3, 320, 17), b"c" * 160)
        self.assertFalse(direction.report(2)["continuous_media"])

    def test_rejects_egress_before_corresponding_ingress(self):
        direction = Direction("forward", 0, 90_000, 90_500)
        direction.ingress.append(12_000, (3, 0, 17), b"a" * 160)
        direction.egress.append(11_000, (3, 0, 17), b"a" * 160)
        self.assertFalse(direction.report(1)["full_media_matched"])

    def test_rejects_ambiguous_reuse_before_delete_confirmation(self):
        def sdp(ip, port):
            return f"c=IN IP4 {ip}\r\nm=audio {port} RTP/AVP 8\r\n".encode()

        def cycle(opened, deleted):
            return [
                (opened, opened + .1, {b"sdp": sdp("192.168.56.10", 21000)},
                 {b"sdp": sdp("192.168.56.20", 12000)}),
                (opened + .2, opened + .3, {b"sdp": sdp("192.168.56.30", 25140)},
                 {b"sdp": sdp("192.168.56.20", 12002)}),
                (deleted, deleted + .1, {}, {}),
            ]

        _, by_tuple, _ = index_directions({b"first": cycle(1, 2), b"second": cycle(3, 4)})
        outbound = by_tuple["192.168.56.20", 12000, "192.168.56.30", 25140]
        self.assertEqual([direction.call_id for direction, _ in outbound], ["first", "second"])
        with self.assertRaisesRegex(ValueError, "alocações NG sobrepostas"):
            index_directions({b"first": cycle(1, 3), b"second": cycle(2, 4)})
