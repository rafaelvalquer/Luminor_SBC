from inspect import signature
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from hold_sip import SBC, UAC, UAS
from opus_passthrough import prepare_source as prepare_opus_source
from rc2_runner import run_processes
import standard_transcoding_probe as probe


def sdp(host, pt, mapping, direction="sendrecv"):
    return f"v=0\r\nc=IN IP4 {host}\r\nm=audio 22000 RTP/AVP {pt}\r\na=rtpmap:{pt} {mapping}\r\na={direction}\r\n"


class StandardPairTest(unittest.TestCase):
    def test_sdp_checks_codec_and_direction(self):
        for codec, pt, mapping in (("PCMU", 0, "PCMU/8000"), ("G722", 9, "G722/8000"),
                                   ("OPUS", 96, "opus/48000/2")):
            with self.subTest(codec=codec):
                accepted = sdp(UAS, pt, mapping)
                self.assertEqual(probe.sdp_port(accepted, UAS, codec), 22000)
                for rejected in (sdp(UAS, pt, mapping, "sendonly"),
                                 sdp(UAS, pt, "PCMA/8000"), sdp(UAC, pt, mapping)):
                    with self.assertRaises(ValueError):
                        probe.sdp_port(rejected, UAS, codec)

    def test_rtp_rejects_wrong_port_and_payload_type(self):
        descriptions = {(UAS, SBC): {"porta": 22000, "codec": "PCMU"},
                        (SBC, UAS): {"porta": 30000, "codec": "PCMU"}}
        for packet_port, pt in ((30000, 0), (30002, 0), (30000, 8)):
            with self.subTest(port=packet_port, pt=pt):
                packet = struct.pack("!BBHII", 0x80, pt, 1, 160, 1) + b"\x7f" * 160
                fields = ("1.500000001", UAS, SBC, "22000", str(packet_port), packet.hex())
                with patch.object(probe, "rows", side_effect=(iter(()), iter((fields,)))):
                    if (packet_port, pt) == (30000, 0):
                        frame, = probe.read_frames(Path("call.pcap"), descriptions)
                        self.assertEqual(frame[0:5], (1_500_000_001, (UAS, SBC), 1, 160, 1))
                    else:
                        with self.assertRaises(ValueError):
                            list(probe.read_frames(Path("call.pcap"), descriptions))

    def test_opus_accepts_variable_size_rtp(self):
        descriptions = {(SBC, UAS): {"porta": 30000, "codec": "OPUS"},
                        (UAS, SBC): {"porta": 22000, "codec": "OPUS"}}
        payloads = (b"\x11" * 70, b"\x22" * 87)
        frames = [("1.5", SBC, UAS, "30000", "22000",
                   (struct.pack("!BBHII", 0x80, 96, i, 960*i, 7) + payload).hex())
                  for i, payload in enumerate(payloads)]
        with patch.object(probe, "rows", side_effect=(iter(()), iter(frames))):
            self.assertEqual(tuple(frame[-1] for frame in probe.read_frames(Path("call.pcap"), descriptions)), payloads)

    def test_media_cannot_bypass_relay(self):
        with patch.object(probe, "rows", return_value=iter((("42",),))):
            with self.assertRaisesRegex(ValueError, "direto"):
                list(probe.read_frames(Path("call.pcap"), {}))

    def test_chain_pair_reconciles_bytes_and_requires_both_directions(self):
        media = {(UAC, SBC): {"bytes": 32000}, (UAS, SBC): {"bytes": 32000}}
        forward = {"chain": "PCMA/8000 -> PCMU/8000", "num": 0, "packets": 200,
                   "bytes": 32000, "samples": 32000}
        reverse = dict(forward, chain="PCMU/8000 -> PCMA/8000")
        probe.verify_chains([forward, reverse], "PCMU", media)
        for broken in ([forward], [forward, forward], [forward, dict(reverse, bytes=31999)]):
            with self.assertRaises(ValueError):
                probe.verify_chains(broken, "PCMU", media)

    def test_opus_replay_option_is_opt_in(self):
        self.assertEqual(signature(run_processes).parameters["uas_sipp_options"].default, ())
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "opensips.cfg"
            for codec, options in (("PCMU", ()), ("OPUS", ("-mp", "22000"))):
                with self.subTest(codec=codec):
                    out = root / codec
                    out.mkdir()
                    with (patch.object(probe, "configure_pair", return_value=config),
                          patch.object(probe, "prepare_sources", return_value={UAC: root, UAS: root}),
                          patch.object(probe.subprocess, "run"),
                          patch.object(probe, "run_processes") as run):
                        probe.run(out, root, root, codec, probe.NATIVE_CPUS)
                        self.assertEqual(run.call_args.kwargs["uas_sipp_options"], options)

    def test_opus_pcap_initial_timestamp_preserves_timestamp_steps(self):
        with tempfile.TemporaryDirectory() as folder:
            for options, stamps in (({}, [0, 960]), ({"initial_timestamp": 48_000}, [48_000, 48_960])):
                with self.subTest(options=options):
                    with (patch("opus_passthrough.source", return_value=iter((b"x", b"y"))),
                          patch("opus_passthrough.subprocess.run") as text2pcap):
                        prepare_opus_source(Path(folder), "uas", 880, 2, **options)
                    lines = text2pcap.call_args.kwargs["input"].decode("ascii").splitlines()
                    packets = (bytes.fromhex(line[7:]) for line in lines if line.startswith("000000 "))
                    observed = [struct.unpack_from("!I", packet, 4)[0] for packet in packets]
                    self.assertEqual(observed, stamps)

    def test_prepare_opus_replay_fixture(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)

            def fake_opus(path, endpoint, tone, frames, *, initial_timestamp):
                self.assertEqual((endpoint, tone, frames, initial_timestamp), ("uas", 880, 200, 48_000))
                (path / "uas.opus").write_bytes(b"\x00" * 16000)

            with patch.object(probe, "prepare_opus_source", side_effect=fake_opus):
                sources = probe.prepare_sources(out, "OPUS")
            self.assertEqual(sources[UAC].stat().st_size, 32000)
            uas = (out / "uas.xml").read_text(encoding="utf8")
            self.assertIn('play_pcap_audio="uas-rtp.pcap"', uas)
            self.assertIn("m=audio [media_port] RTP/AVP 96", uas)
            self.assertIn('advance_state="false"', uas)


if __name__ == "__main__":
    unittest.main()
