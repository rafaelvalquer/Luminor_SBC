from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from hold_sip import SBC, UAC, UAS
import pcmu_load as load


class LoadTest(unittest.TestCase):
    def test_ng_count_and_transcoders(self):
        reply = {"result": "ok", "calls": ["first", "second"]}
        load.confirm_ng(reply, [], 2)
        for invalid in (dict(reply, calls=["first"]), dict(reply, calls=["first", "first"]),
                        dict(reply, calls=["first", {}]), dict(reply, result="error")):
            with self.assertRaises(ValueError):
                load.confirm_ng(invalid, [], 2)
        with self.assertRaises(ValueError):
            load.confirm_ng(reply, [{"chain": "PCMU/8000 -> PCMA/8000"}], 2)

    def inspect(self, *, corrupt=False, missing=False, sampled_ns=1_500_000_000, codec="PCMU"):
        ports = {(UAC, SBC): {(21000, 30000), (21002, 30004)},
                 (SBC, UAC): {(30000, 21000), (30004, 21002)},
                 (UAS, SBC): {(22000, 30002), (22002, 30006)},
                 (SBC, UAS): {(30002, 22000), (30006, 22002)}}
        _, payload_size, _ = load.PROFILES[codec]
        payloads = {UAC: bytes(payload_size), UAS: b"\x55" * payload_size}
        timestamp_step = 960 if codec == "OPUS" else 160
        ssrc = 0
        packets = []
        for pair, declared in ports.items():
            for key in sorted(declared):
                ssrc += 1
                if missing and ssrc == 8:
                    continue
                payload = payloads[load.INGRESS[pair]]
                for index in range(load.FRAMES):
                    body = bytes([34]) * 160 if corrupt and ssrc == 8 and index == 20 else payload
                    packets.append((1_000_000_000 + index * 20_000_000, pair, key, index, index * timestamp_step, ssrc, body))
        sip = {"plateau_start_ns": 500_000_000, "plateau_end_ns": 5_500_000_000}
        latency = {"latency_ms": {"ingress_to_egress": {"p99": 4.5}}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            capture = root / "call.pcap"
            capture.touch()
            sources = {host: root / host for host in payloads}
            for host, payload in payloads.items():
                sources[host].write_bytes(payload * load.FRAMES)
            with (patch.object(load, "verify"), patch.object(load, "joint_window", return_value=sip),
                  patch.object(load, "sdp_ports", return_value=ports) as negotiated,
                  patch.object(load, "rows", return_value=iter(())),
                  patch.object(load, "media_packets", return_value=iter(packets)),
                  patch.object(load, "routing_latency", return_value=latency),
                  patch.object(load, "verify_opus_sdp") as opus_sdp):
                proof = load.inspect_capture(capture, 2, sources, sampled_ns, codec)
                pt = {"PCMU": 0, "G722": 9, "G729": 18, "OPUS": 96}[codec]
                if codec == "OPUS":
                    opus_sdp.assert_called_once_with(capture)
                else:
                    opus_sdp.assert_not_called()
                negotiated.assert_called_once_with(capture, pt, 2, egress_pt=pt)
                return proof

    def test_checks_every_negotiated_stream(self):
        proof = self.inspect()
        self.assertTrue(proof["meta_p99_atendida"])
        self.assertEqual(len(proof["rtp"]), 4)
        for leg in proof["rtp"].values():
            self.assertEqual(len(leg), 2)
            self.assertEqual([flow["frames"] for flow in leg], [200, 200])

    def test_alternative_codecs_check_the_negotiated_payload_type_and_all_streams(self):
        for codec in ("G722", "G729", "OPUS"):
            with self.subTest(codec=codec):
                proof = self.inspect(codec=codec)
                self.assertEqual(len(proof["rtp"]), 4)
                self.assertTrue(proof["meta_p99_atendida"])

    def test_rejects_a_single_missing_or_corrupt_stream(self):
        with self.assertRaisesRegex(ValueError, "divergem do SDP"):
            self.inspect(missing=True)
        with self.assertRaisesRegex(ValueError, "diverge da fonte"):
            self.inspect(corrupt=True)

    def test_ng_sample_must_overlap_all_rtp_streams(self):
        with self.assertRaisesRegex(ValueError, "fora do fluxo RTP"):
            self.inspect(sampled_ns=900_000_000)


if __name__ == "__main__":
    unittest.main()
