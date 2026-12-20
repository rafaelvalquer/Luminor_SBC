from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixed_operational_capture import capture_limit_mib, compare_captures


def row(source, destination, payload, nanos):
    fields = ("192.168.57.10", str(source), "192.168.57.20", str(destination), payload.hex(), f"1.{nanos:09d}")
    return ("\t".join(fields) + "\n").encode()


def results(*captures):
    for capture in captures:
        wrapper = MagicMock()
        child = wrapper.__enter__.return_value
        child.stdout = iter(capture)
        child.wait.return_value = 0
        yield wrapper


class OperationalCaptureTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.operational = Path(temporary.name) / "operational.pcap"
        self.generator = Path(temporary.name) / "generator.pcap"
        for capture in (self.operational, self.generator):
            capture.touch()

    def test_limits_capture_quota(self):
        self.assertEqual(capture_limit_mib(None), 128)
        self.assertEqual(capture_limit_mib("768"), 768)
        for invalid in ("0", 127, 1025, True):
            with self.assertRaisesRegex(ValueError, "operational PCAP quota"):
                capture_limit_mib(invalid)

    def test_reconciles_reference_packets_and_separates_late_bye(self):
        sip = row(5060, 5060, b"INVITE sip:7000 SIP/2.0", 100)
        media = row(31010, 20000, b"rtp", 200)
        bye = row(5060, 5060, b"BYE sip:7000 SIP/2.0", 300)
        response = row(5060, 5060, b"SIP/2.0 200 OK\r\nCSeq: 2 BYE\r\n", 301)
        with patch("mixed_operational_capture.subprocess.Popen", side_effect=results(
                (sip, media), (media, sip, bye, response))):
            self.assertEqual(compare_captures(self.operational, self.generator, "sip-media"),
                             {"sip_packets": 3, "media_packets": 1, "post_qualification_bye_packets": 2,
                              "qualification_packet_multiset_matches": True})

    def test_late_or_same_dialog_cannot_hide_missing_or_extra_packets(self):
        invite = row(5060, 5060, b"INVITE sip:7000 SIP/2.0", 100)
        bye = row(5060, 5060, b"BYE sip:7000 SIP/2.0", 200)
        other = row(5060, 5060, b"OPTIONS sip:7000 SIP/2.0", 300)
        for packets in ((invite,), (invite, bye, bye), (invite, bye, other)):
            with self.subTest(packets=packets), patch("mixed_operational_capture.subprocess.Popen", side_effect=results(
                    (invite, bye), packets)):
                with self.assertRaises(RuntimeError):
                    compare_captures(self.operational, self.generator, "sip")

    def test_reference_multiplicity_is_consumed_independently_of_order(self):
        invite = row(5060, 5060, b"INVITE sip:7000 SIP/2.0", 100)
        media = row(31010, 20000, b"rtp", 110)
        duplicate = row(31010, 20000, b"rtp", 120)
        bye = row(5060, 5060, b"BYE sip:7000 SIP/2.0", 130)
        later_bye = row(5060, 5060, b"BYE sip:7000 SIP/2.0", 140)
        reference = (invite, media, duplicate, bye)
        with patch("mixed_operational_capture.subprocess.Popen", side_effect=results(
                reference, (media, invite, duplicate, bye, later_bye))):
            proof = compare_captures(self.operational, self.generator, "sip-media")
        self.assertEqual((proof["media_packets"], proof["post_qualification_bye_packets"]), (2, 1))
        with patch("mixed_operational_capture.subprocess.Popen", side_effect=results(
                reference, (media, invite, bye, later_bye))):
            with self.assertRaisesRegex(RuntimeError, "differs from qualification"):
                compare_captures(self.operational, self.generator, "sip-media")

    def test_selected_packets_require_udp_payload(self):
        empty = row(5060, 5060, b"", 100)
        with patch("mixed_operational_capture.subprocess.Popen", side_effect=results((empty,))):
            with self.assertRaisesRegex(RuntimeError, "missing its UDP payload"):
                compare_captures(self.operational, self.generator, "sip")


if __name__ == "__main__":
    unittest.main()
