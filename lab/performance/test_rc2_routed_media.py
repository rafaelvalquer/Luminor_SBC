"""Regressões do validador RC.2 roteado e do pacote por papel."""
from hashlib import sha256
import io
import math
from pathlib import Path
import struct
import tarfile
import unittest
from unittest.mock import Mock

from rc2_routed_media import PTIME_NS, Stream, fixture_digest, tone_is_present
from routed_calibration import command
from routed_rc2 import RoutedRc2


class RoutedRc2Test(unittest.TestCase):
    def test_stream_hash_survives_sequence_wraps_and_bounded_reorder(self):
        frames = 131_100
        start_seq = 65533
        start_ts = 2**32 - 480
        first = 1_000_000_000
        payload = [bytes([n])*20 for n in range(5)]
        expected = sha256()
        for index in range(frames):
            expected.update(payload[index % 5])

        def report(corrupt=False):
            stream = Stream((start_seq + 1) % 65536, (start_ts+160) % 2**32, 7, frames)
            order = [1, 0]
            order.extend(range(2, 65536))
            order.extend((65537, 65536))
            order.extend(range(65538, frames))
            for seen, index in enumerate(order):
                block = payload[index % 5]
                if corrupt and index == 65538:
                    block = bytes([255]) + block[1:]
                stream.add((start_seq+index) % 65536, (start_ts+160*index) % 2**32,
                           7, block, first+seen*PTIME_NS, True)
            return stream.finish((first, first+frames*PTIME_NS))

        regular = report()
        self.assertEqual((regular["seq"], regular["timestamp"]), (start_seq, start_ts))
        self.assertEqual(regular["payload_sha256"], expected.hexdigest())
        self.assertNotEqual(report(corrupt=True)["payload_sha256"], expected.hexdigest())

    def test_stream_refuses_loss_duplicate_and_uncovered_audio(self):
        for kind in ("loss", "duplicate", "window"):
            with self.subTest(kind=kind):
                stream = Stream(0, 0, 1, 60)
                with self.assertRaisesRegex(ValueError, "Lacuna|duplicado|insuficiente"):
                    for index in range(60):
                        if kind == "loss" and index == 3:
                            continue
                        seq = 2 if kind == "duplicate" and index == 3 else index
                        stream.add(seq, seq*160, 1, b"media", index*PTIME_NS, kind != "window")
                    stream.finish((0, 60*PTIME_NS))

    def test_tone_accepts_correct_signal_and_rejects_wrong_frequency(self):
        tone = [int(4000*math.sin(2*math.pi*440*i/8000)) for i in range(1600)]
        pcm = struct.pack("<1600h", *tone)
        self.assertTrue(tone_is_present(pcm, 440))
        self.assertFalse(tone_is_present(pcm, 880))
        self.assertFalse(tone_is_present(bytes(3200), 440))

    def test_bundle_retains_binary_integrity_and_role_isolation(self):
        rc2 = RoutedRc2("PCMU", "reference", b"tone\r\nalaw", b"compressed\r\n", b"ELF\r\n")
        for role, host in (("sbc", "hostinger"), ("generator", "lightsail")):
            with self.subTest(role=role):
                from base64 import b64decode
                ssh, archive = command(role, "3"*12, b"runtime", (10, 30), host, caps=5, rc2=rc2)
                self.assertIn("30", ssh[-1])
                with tarfile.open(fileobj=io.BytesIO(b64decode(archive))) as package:
                    with package.extractfile("rc2/PCMU/source.g711") as fixture:
                        self.assertEqual(fixture.read(), rc2.source_g711)
                    self.assertEqual("rc2/libbcg729.so.0" in package.getnames(), role == "sbc")
                    self.assertEqual("engines/opensips/compile-trunks.py" in package.getnames(), role == "sbc")
                    self.assertEqual("p0-uas-g729.xml" in package.getnames(), role == "generator")
        with self.assertRaises(ValueError):
            command("sbc", "3"*12, b"runtime", (10, 30), "lightsail", "kernel", 5, rc2)

    def test_fixture_digest_uses_full_stream_including_partial_repeat(self):
        source = Mock(spec=Path)
        source.read_bytes.return_value = b"abcd"
        self.assertEqual(fixture_digest(source, 7), sha256(b"abcdabc").hexdigest())
