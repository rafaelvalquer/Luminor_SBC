from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from audit_virtio_cadence import UAC_IP, UAS_IP, SBC_IP, audit, extract, peak_span, relay_ingress, sequence_gaps


class CadenceTest(unittest.TestCase):
    def test_peak_excludes_upper_boundary_and_keeps_first_tie(self):
        host = dict(zip("abcde", (9000, 11000, 12000, 18000, 19000)))
        guest = dict(zip("abcde", (100_000, 101_000, 102_000, 103_000, 104_000)))
        result = peak_span(list(host), {"host": host, "guest": guest}, "host")
        self.assertEqual(result, {
            "packets": 4,
            "local_span_ms": 9,
            "peer_span_ms": 3,
            "start_epoch_local": 0.009,
        })

    def test_compares_same_packets_even_if_guest_peak_selects_different_ones(self):
        host = dict(zip("abcdefgh", (0, 1000, 2000, 3000, 100_000, 110_000, 120_000, 130_000)))
        guest = dict(zip("abcdefgh", (
            1_000_000, 1_020_000, 1_040_000, 1_060_000,
            1_100_000, 1_101_000, 1_102_000, 1_103_000,
        )))
        clocks = {"host": host, "guest": guest}
        host_peak = peak_span(list(host), clocks, "host")
        guest_peak = peak_span(list(host), clocks, "guest")
        self.assertEqual((host_peak["local_span_ms"], host_peak["peer_span_ms"]), (3, 60))
        self.assertEqual((guest_peak["local_span_ms"], guest_peak["peer_span_ms"]), (3, 30))

    def test_sequence_gaps_wrap_and_omit_gaps_with_missing_packets(self):
        first = ("uac", "sbc", 30000, 12000, 65535, 2**32 - 160, 1, b"one")
        second = ("uac", "sbc", 30000, 12000, 0, 0, 1, b"two")
        fourth = ("uac", "sbc", 30000, 12000, 2, 320, 1, b"four")
        trace = {first: 4000, second: 24_000, fourth: 64_000}
        summary = sequence_gaps(list(trace), trace)
        self.assertEqual(summary["adjacent_pairs"], 1)
        self.assertEqual(summary["gap_ms"]["p99"], 20)

    def test_extraction_rejects_duplicate_datagram_identity(self):
        payload = struct.pack("!BBHII", 0x80, 8, 17, 160, 123) + b"A" * 160
        packet = UAC_IP, SBC_IP, 21000, 12000, payload, 172
        with patch("audit_virtio_cadence._iter_pcap", return_value=iter([(1, packet, 1), (2, packet, 1)])), patch(
            "audit_virtio_cadence._ipv4_udp", side_effect=lambda parsed, _: parsed
        ):
            with self.assertRaisesRegex(ValueError, "identidade RTP repetida"):
                extract(Path("fixture.pcap"), 2)

    def test_peak_traces_egress_back_to_spread_ingress_on_host(self):
        def packet(src, dst, number):
            rtp = struct.pack("!BBHII", 0x80, 8, number, 160 * number, 123) + b"A" * 160
            return src, dst, 21000, 12000, number, 160 * number, 123, rtp

        first = packet(UAC_IP, SBC_IP, 1)
        second = packet(UAC_IP, SBC_IP, 2)
        a = packet(SBC_IP, UAS_IP, 1)
        b = packet(SBC_IP, UAS_IP, 2)
        host = {first: 1000, second: 1_001_000, a: 2_000_000, b: 2_001_000}
        guest = {a: 5_000_000, b: 5_002_000}
        peak = peak_span([a, b], {"host": host, "guest": guest}, "host", relay_ingress(host))
        self.assertEqual(peak["paired_ingress_on_host"]["packets"], 2)
        self.assertEqual(peak["paired_ingress_on_host"]["span_ms"], 1000)
        self.assertEqual(peak["peer_span_ms"], 2)

    def test_extraction_rejects_timestamp_regression_as_large_as_the_window(self):
        header = struct.pack("!BBHII", 0x80, 8, 17, 160, 123)
        first = UAC_IP, SBC_IP, 21000, 12000, header + b"A" * 160, 172
        second = UAC_IP, SBC_IP, 21000, 12000, header + b"B" * 160, 172
        with patch("audit_virtio_cadence._iter_pcap", return_value=iter([(1.01, first, 1), (1, second, 1)])), patch(
            "audit_virtio_cadence._ipv4_udp", side_effect=lambda parsed, _: parsed
        ):
            with self.assertRaisesRegex(ValueError, "recuo do relógio"):
                extract(Path("fixture.pcap"), 2)

    def test_cadence_keeps_parity_and_counterparts_with_identical_rtp_in_two_shards(self):
        shards = [
            {"index": 0, "uac_ip": UAC_IP, "uas_ip": UAS_IP},
            {"index": 1, "uac_ip": "192.168.56.101", "uas_ip": "192.168.56.151"},
        ]
        payload = struct.pack("!BBHII", 0x80, 8, 17, 160, 123) + b"A" * 160
        host = {}
        for index, shard in enumerate(shards):
            uac, uas = shard["uac_ip"], shard["uas_ip"]
            start = 100_000 + 500 * index
            for caller, callee, offset in ((uac, uas, 0), (uas, uac, 2_000)):
                host[caller, SBC_IP, 21000, 12000, 17, 160, 123, payload] = start + offset
                host[SBC_IP, callee, 12000, 21000, 17, 160, 123, payload] = start + offset + 100 * (index + 1)
        guest = {key: at + 50 for key, at in host.items()}
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "rtpengine.log").touch()
            with (
                patch("audit_virtio_cadence.recorded_shards", return_value=shards),
                patch("audit_virtio_cadence.capture", return_value=(Path("fixture.pcap"), "", len(host))),
                patch("audit_virtio_cadence.verify_load", return_value=((0, 1), {}, {})),
                patch("audit_virtio_cadence.extract", side_effect=[host, guest, host, dict(list(guest.items())[:-1])]),
            ):
                result = audit(root)
                self.assertEqual(result["directions"]["sbc_to_guest"]["all"]["packets"], 4)
                for index, shard in enumerate(result["shards"]):
                    peak = shard["directions"]["sbc_to_guest"]["uas"]["host"]["peak"]["paired_ingress_on_host"]
                    self.assertEqual(peak["packets"], 1)
                    self.assertEqual(peak["forward_delay_ms"]["p99"], 0.1 * (index + 1))
                with self.assertRaisesRegex(ValueError, "capturas divergem"):
                    audit(root)
