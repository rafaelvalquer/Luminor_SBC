from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
import unittest

from protocol_canary import verify


SBC = "192.168.56.20"
CALLER, CALLEE = "192.168.56.10", "192.168.56.30"


def udp(src, dst, sport, dport, body, ident=0):
    ethernet = bytes(12) + bytes.fromhex("0800")
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 28 + len(body), ident, 0, 64, 17, 0,
                     socket.inet_aton(src), socket.inet_aton(dst))
    return ethernet + ip + struct.pack("!HHHH", sport, dport, 8 + len(body), 0) + body


def sip(method, cseq, response=False):
    line = "SIP/2.0 200 OK" if response else f"{method} sip:a@localhost SIP/2.0"
    return f"{line}\r\nCall-ID: proof\r\nCSeq: {cseq} {method}\r\n\r\n".encode()


def packets():
    sip_packets = [
        udp(CALLER, SBC, 5070, 5060, sip(method, cseq))
        if not response else udp(SBC, CALLER, 5060, 5070, sip(method, cseq, True))
        for method, cseq in (("INVITE", 1), ("INVITE", 2), ("BYE", 3)) for response in (False, True)
    ]
    ng_packets = []
    for index, verb in enumerate((b"offer", b"answer", b"delete"), 1):
        cookie = f"ng{index} ".encode()
        ng_packets.extend((
            udp("127.0.0.1", "127.0.0.1", 42000, 22250, cookie + b"d7:command" + str(len(verb)).encode()
                + b":" + verb + b"e"),
            udp("127.0.0.1", "127.0.0.1", 22250, 42000, cookie + b"d6:result2:oke"),
        ))
    media = bytes.fromhex("8008000000000000deedbeef") + b"\xd5" * 160
    audio = [udp(src, dst, 33000, 33002, media) for src, dst in
             ((CALLER, SBC), (SBC, CALLEE), (CALLEE, SBC), (SBC, CALLER))]
    return sip_packets + ng_packets + audio


class ProtocolCanaryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.frames = packets()
        (self.directory / "tcpdump.log").write_text("0 packets dropped by kernel\n")

    def save(self, monotonic=None, wall=None, *, inversion=True, dropped=0, truncated=False):
        if monotonic is None:
            monotonic = self.frames
        if wall is None:
            wall = self.frames
        rows = ["ready", *(f"{1000 + 10 * n},{frame.hex()}" for n, frame in enumerate(monotonic)),
                f"dropped,{dropped}"]
        (self.directory / "monotonic.log").write_text("\n".join(rows) + "\n")
        pcap = bytearray(bytes.fromhex("d4c3b2a1") + struct.pack("<HHIIII", 2, 4, 0, 0, 65535, 1))
        for n, frame in enumerate(wall):
            timestamp = n - 2 if inversion and n == 4 else n
            capture = frame[:-1] if truncated and n == 5 else frame
            pcap.extend(struct.pack("<IIII", 7, timestamp, len(capture), len(frame)))
            pcap.extend(capture)
        (self.directory / "wall.pcap").write_bytes(pcap)

    def check(self):
        return verify(self.directory, sbc_ip=SBC, sip_port=5060, ng_ports={22250}, rtp_pt=8, require_reinvite=True)

    def test_matches_full_datagrams_with_wall_clock_backstep(self):
        self.save()
        result = self.check()
        self.assertEqual(result["capture_realtime_backsteps"], 1)
        self.assertEqual(result["packets_by_protocol"], {"sip": 6, "ng": 6, "rtp": 4})
        self.assertEqual(result["sip"]["dialogs_with_reinvite"], 1)

    def test_different_late_bytes_do_not_join(self):
        self.save(wall=self.frames[:-1] + [self.frames[-1][:-1] + b"\xe0"])
        with self.assertRaisesRegex(ValueError, "sem par exato"):
            self.check()

    def test_identical_retransmission_is_ambiguous(self):
        self.frames.append(self.frames[0])
        self.save()
        with self.assertRaisesRegex(ValueError, "identidade ambígua"):
            self.check()

    def test_retransmission_with_distinct_ipv4_id_can_join(self):
        clone = bytearray(self.frames[0])
        clone[19] = 1
        self.frames.append(bytes(clone))
        self.save()
        self.assertEqual(self.check()["sip"]["invite_requests"], 3)

    def test_ng_time_inversion_is_not_repaired(self):
        source = self.frames.copy()
        source[6:8] = reversed(source[6:8])
        self.save(monotonic=source)
        with self.assertRaisesRegex(ValueError, "ACK ok"):
            self.check()

    def test_one_way_audio_fails(self):
        self.frames.pop()
        self.save()
        with self.assertRaisesRegex(ValueError, "mídia bidirecional"):
            self.check()

    def test_pcap_snaplen_truncation_fails(self):
        self.save(truncated=True)
        with self.assertRaisesRegex(ValueError, "comprimento ou timestamp PCAP inesperado"):
            self.check()

    def test_ring_drop_fails(self):
        self.save(dropped=1)
        with self.assertRaisesRegex(ValueError, "descartes"):
            self.check()


if __name__ == "__main__":
    unittest.main()
