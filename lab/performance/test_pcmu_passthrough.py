import hashlib
import json
from ipaddress import ip_address
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from hold_sip import SBC, UAC, UAS
from pcmu_passthrough import (FRAMES, G729_MANIFEST, ROOT, load_g729, prepare, render_fixture,
                              verify_media, verify_ng_snapshot)
from rc2_runner import LIBRARY
from test_bridge_internal_latency import pcap


PORTS = {
    (UAC, SBC): {(21000, 20000)}, (SBC, UAS): {(20002, 22000)},
    (UAS, SBC): {(22000, 20002)}, (SBC, UAC): {(20000, 21000)},
}
EARLY = bytes([0x32]) * 160
LATE = bytes([0x93]) * 160
TONES = {(UAC, SBC): EARLY, (SBC, UAS): EARLY, (UAS, SBC): LATE, (SBC, UAC): LATE}
DIGESTS = {440: hashlib.sha256(EARLY * FRAMES).hexdigest(),
           880: hashlib.sha256(LATE * FRAMES).hexdigest()}


def packets(*, modify=None, exclude=None, pt=0, size=160):
    legs = []
    for pair, ports in PORTS.items():
        if pair == exclude:
            continue
        source, destination = next(iter(ports))
        for index in range(FRAMES):
            media = TONES[pair][:size]
            if pair == modify and index == 100:
                media = b"\xff" + media[1:]
            header = struct.pack("!BBHII", 0x80, pt, (65_500 + index) % 65_536,
                                 (2**32 - 800 + index * 160) % 2**32, 1)
            legs.append((10 + index * 20 + (2 if pair[0] == SBC else 0),
                         tuple(ip_address(address).packed for address in pair),
                         source, destination, header + media))
    return pcap(legs)


class PcmuPassthroughTest(unittest.TestCase):
    def test_scenarios_negotiate_pt_zero_and_keep_dialog(self):
        for endpoint in ("uac", "uas"):
            fixture = ROOT / "lab" / "sipp" / f"p0-{endpoint}.xml"
            rendered = render_fixture(fixture.read_text(encoding="utf-8"), endpoint)
            document = ElementTree.fromstring(rendered)
            self.assertIn("RTP/AVP 0", rendered)
            self.assertIn("a=rtpmap:0 PCMU/8000", rendered)
            self.assertIn("CSeq", rendered)
            self.assertIn("ACK", rendered)
            self.assertIn("BYE", rendered)
            self.assertEqual(document.find(".//exec").get("rtp_stream"), f"{endpoint}.mulaw,1,0,PCMU/8000")

    def test_four_pt0_flows_preserve_payload_and_check_both_audio_outputs(self):
        def verify_audio_fixture(path, leg, seconds):
            self.assertEqual(seconds, 4)
            expected = EARLY if leg.tone == 440 else LATE
            self.assertEqual(Path(path).read_bytes(), expected * FRAMES)
            return 20, 20

        with TemporaryDirectory() as folder, patch("pcmu_passthrough.verify_audio",
                                                   side_effect=verify_audio_fixture) as audio:
            result = verify_media(packets(), PORTS, (1_000_000_000, 3_000_000_000), DIGESTS, Path(folder))
        self.assertEqual(audio.call_count, 2)
        for name, tone in (("uac_sbc", 440), ("sbc_uas", 440), ("uas_sbc", 880), ("sbc_uac", 880)):
            self.assertEqual(result[name]["payload_sha256"], DIGESTS[tone])
            self.assertEqual(result[name]["frames"], FRAMES)
            self.assertEqual(result[name]["window_frames"], 100)
        self.assertEqual(result["sbc_uac"]["janelas_tom_validas"], 20)

    def test_ng_requires_no_transcoding_and_no_residual_sessions(self):
        empty = {"result": "ok", "calls": [], "limit_reached": False}
        with TemporaryDirectory() as folder:
            snapshot = Path(folder) / "ng.json"
            snapshot.write_text(json.dumps({"sessoes": empty, "transcoders": []}), encoding="utf-8")
            verify_ng_snapshot(snapshot)
            for sessions, transcoders in (({**empty, "calls": ["test"]}, []), (empty, [{"num": 0}])):
                with self.subTest(sessions=sessions, transcoders=transcoders):
                    snapshot.write_text(json.dumps({"sessoes": sessions, "transcoders": transcoders}), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "sessões residuais ou transcoding"):
                        verify_ng_snapshot(snapshot)

    def test_g729_negotiates_annex_b_disabled_and_20_ms_on_both_peers(self):
        for endpoint in ("uac", "uas"):
            template = (ROOT / "lab" / "sipp" / f"p0-{endpoint}.xml").read_text(encoding="utf-8")
            rendered = render_fixture(template, endpoint, "G729")
            document = ElementTree.fromstring(rendered)
            self.assertIn("RTP/AVP 18", rendered)
            self.assertIn("a=rtpmap:18 G729/8000", rendered)
            self.assertIn("a=fmtp:18 annexb=no", rendered)
            self.assertIn("a=ptime:20", rendered)
            self.assertEqual(document.find(".//exec").get("rtp_stream"), f"{endpoint}.g729,1,18,G729/8000")

    def test_g729_accepts_private_only_hash_paired_sources(self):
        with TemporaryDirectory() as folder, TemporaryDirectory() as run:
            root = Path(folder)
            output = Path(run)
            manifest_path = root / G729_MANIFEST
            source = {"uac.g729": EARLY[:20] * FRAMES, "uas.g729": LATE[:20] * FRAMES}
            manifest = {"encoder_sha256": LIBRARY["reference"],
                        "sha256": {k: hashlib.sha256(v).hexdigest() for k, v in source.items()}}
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            for name, contents in source.items():
                (root / name).write_bytes(contents)
            prepare(output, "G729", root)
            self.assertEqual(load_g729(output), {**source, G729_MANIFEST: manifest_path.read_bytes()})
            fixture = root / "uac.g729"
            fixture.write_bytes(source[fixture.name][:-1])
            with self.assertRaisesRegex(ValueError, "Duração"):
                load_g729(root)
            fixture.write_bytes(b"\xff" * (20 * FRAMES))
            with self.assertRaisesRegex(ValueError, "Hash"):
                load_g729(root)
            manifest["encoder_sha256"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ELF codificador"):
                load_g729(root)

    def test_g729_proves_20_byte_payload_and_decodes_both_outputs(self):
        fixtures = {440: hashlib.sha256(EARLY[:20] * FRAMES).hexdigest(),
                    880: hashlib.sha256(LATE[:20] * FRAMES).hexdigest()}

        def verify_audio_fixture(path, leg, seconds):
            self.assertEqual((leg.ffmpeg_format, seconds), ("g729", 4))
            expected = EARLY if leg.tone == 440 else LATE
            self.assertEqual(Path(path).read_bytes(), expected[:20] * FRAMES)
            return 20, 20

        with TemporaryDirectory() as folder, patch("pcmu_passthrough.verify_audio",
                                                   side_effect=verify_audio_fixture) as audio:
            evidence = verify_media(packets(pt=18, size=20), PORTS, (1_000_000_000, 3_000_000_000),
                                    fixtures, Path(folder), codec="G729")
        self.assertEqual(audio.call_count, 2)
        self.assertEqual(evidence["sbc_uas"]["payload_sha256"], fixtures[440])
        self.assertEqual(evidence["sbc_uac"]["payload_sha256"], fixtures[880])

    def test_invalid_payload_missing_leg_or_wrong_pt_reject_proof(self):
        for case, reason in (
            (dict(modify=(SBC, UAS)), "Payload PCMU diverge"),
            (dict(exclude=(SBC, UAC)), "Faltou uma das quatro"),
            (dict(pt=8), "Formato RTP diferente"),
        ):
            with self.subTest(case=case), TemporaryDirectory() as folder, patch("pcmu_passthrough.verify_audio"):
                with self.assertRaisesRegex(ValueError, reason):
                    verify_media(packets(**case), PORTS, (1_000_000_000, 3_000_000_000), DIGESTS, Path(folder))


if __name__ == "__main__":
    unittest.main()
