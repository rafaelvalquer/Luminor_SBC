from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from hold_sip import SBC, UAC, UAS
import standard_transcoding_load as load
from standard_transcoding_probe import negotiated_dialogs, verify_chains


class StandardCohortTest(unittest.TestCase):
    def test_unique_port_per_dialog(self):
        reports = [{"establishment_extents": {"call_ids": [f"{host}1", f"{host}2"]}} for host in ("a", "b")]
        rows = []
        for leg, (src, dst, origin, pt, codec) in enumerate(((UAC, SBC, "a", 8, "PCMA"), (SBC, UAC, "a", 8, "PCMA"),
                                                              (SBC, UAS, "b", 0, "PCMU"), (UAS, SBC, "b", 0, "PCMU"))):
            method, status = ("INVITE", "") if leg in (0, 2) else ("", "200")
            for n in (1, 2):
                port = 21000 + 100 * leg + 2 * n
                sdp = f"v=0\r\nc=IN IP4 {src}\r\nm=audio {port} RTP/AVP {pt}\r\na=rtpmap:{pt} {codec}/8000"
                rows.append((src, dst, method, status, f"{origin}{n}", ("SIP/2.0\r\n\r\n" + sdp).encode().hex()))
        with patch("standard_transcoding_probe.rows", return_value=rows):
            result = negotiated_dialogs(Path("x"), "PCMU", *reports)
        self.assertEqual([len(dialogs) for dialogs in result.values()], [2] * 4)
        rows[-1] = (*rows[-1][:-1], rows[-2][-1])
        with patch("standard_transcoding_probe.rows", return_value=rows), self.assertRaisesRegex(ValueError, "distinta"):
            negotiated_dialogs(Path("x"), "PCMU", *reports)

    def test_counters_cover_every_call(self):
        media = {(UAC, SBC): {"bytes": 64000}, (UAS, SBC): {"bytes": 64000}}
        first = {"chain": "PCMA/8000 -> PCMU/8000", "num": 0, "packets": 400, "bytes": 64000, "samples": 64000}
        other = dict(first, chain="PCMU/8000 -> PCMA/8000")
        verify_chains([first, other], "PCMU", media, 2)
        with self.assertRaises(ValueError):
            verify_chains([first, dict(other, packets=200)], "PCMU", media, 2)

    def test_refuses_media_outside_negotiated_ports(self):
        from ipaddress import IPv4Address
        pair = UAC, SBC
        desc = {pair: {"a": {"porta": 21000, "codec": "PCMA"}}, pair[::-1]: {"a": {"porta": 30000, "codec": "PCMA"}}}
        packet = bytes([0x80, 8]) + struct.pack("!HII", 1, 160, 1) + bytes(160)
        udp = struct.pack("!HHHH", 21002, 30000, 8 + len(packet), 0) + packet
        ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20+len(udp), 0, 0, 64, 17, 0,
                         IPv4Address(UAC).packed, IPv4Address(SBC).packed)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "call.pcap"
            path.touch()
            with patch.object(load, "packets", return_value=[(1, ip+udp)]), self.assertRaisesRegex(ValueError, "portas"):
                load.media_flows(path, desc)
