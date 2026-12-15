"""Regressões do validador RC.2 roteado e do pacote por papel."""
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import struct
import tarfile
import unittest
from unittest.mock import Mock, patch

from rc2_routed_media import PTIME_NS, Stream, fixture_digest, tone_is_present
from routed_calibration import command, rc2_link_deficits
from routed_rc2 import LIBRARY, PROBE, RoutedRc2, proof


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

    def test_identity_proof_uses_distinct_hashes_for_elf_and_sip_config(self):
        config = b"profile bytes"
        runtime = "/tmp/candidate"
        library = LIBRARY["reference"]
        with (
            patch("routed_rc2.Path.read_text", side_effect=["7", runtime]),
            patch("routed_rc2.Path.open", return_value=io.BytesIO(config)),
            patch("routed_rc2.os.readlink", return_value=f"{runtime}/bin/rtpengine"),
            patch("routed_rc2.os.sched_getaffinity", return_value={0, 1}, create=True),
            patch.dict(PROBE, mapped_hash=Mock(return_value=library)),
            patch("routed_rc2.exchange", side_effect=[{"result": "pong"}, {"result": "ok", "calls": []}]),
            patch("routed_rc2.statistics", return_value=[]),
            patch("builtins.print") as output,
        ):
            proof(Path("rc2"), "reference", 22230, "PCMA", "before", 0, 0)
        self.assertEqual(json.loads(output.call_args.args[0]), {
            "variant": "reference", "codec": "PCMA", "ng_port": 22230, "elf_sha256": library,
            "perfil_sip_sha256": sha256(config).hexdigest(), "cpu_affinity": [0, 1],
            "chains": [], "sessions_after": 0,
        })

    def test_link_deficit_requires_complete_captures_and_tracks_direction(self):
        gen_counts = {"g711_entrada": 37500, "g729_entrada": 37500,
                      "g711_saida": 37497, "g729_saida": 37490}
        sbc_counts = {"g711_entrada": 37492, "g729_entrada": 37497,
                      "g711_saida": 37497, "g729_saida": 37492}
        generator = {"capture_complete": True, "rc2_counts": gen_counts}
        sbc = {"capture_complete": True, "rtp": {"legs": {
            name: {"pacotes": count} for name, count in sbc_counts.items()
        }}}
        self.assertEqual(rc2_link_deficits(generator, sbc),
                         {"g711_entrada": 8, "g729_entrada": 3, "g729_saida": 2})
        sbc["capture_complete"] = False
        self.assertEqual(rc2_link_deficits(generator, sbc), {})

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
