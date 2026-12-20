from hashlib import sha256
import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

from mixed_workload_budget import endpoint_span, qualification_capture_mib

HERE = Path(__file__).resolve().parent
# Only the unused PostgreSQL collector imports this POSIX module on Windows.
if os.name == "nt":
    with patch.dict(sys.modules, {"pwd": ModuleType("pwd")}):
        SBC = runpy.run_path(str(HERE / "verify-mixed-cdr.py"))
else:
    SBC = runpy.run_path(str(HERE / "verify-mixed-cdr.py"))
RTP = runpy.run_path(str(HERE / "verify-mixed-cdr-rtp.py"))
INSPECT = runpy.run_path(str(HERE / "inspect-routing-benchmark-native.py"))


class MixedClassTests(unittest.TestCase):
    def test_balanced_default_and_three_profiles_share_budget(self):
        rates = SBC["per_class_rates"]
        self.assertEqual(rates(4, None, None, 10), ({"bridge": 4, "transcode": 4}, False))
        for bridge, transcode in ((8, 2), (2, 8), (5, 5)):
            self.assertEqual(rates(4, bridge, transcode, 10), ({"bridge": bridge, "transcode": transcode}, True))
            self.assertEqual(10 * (bridge + transcode), 100)
        self.assertEqual(rates(4, 11, 11, 300), ({"bridge": 11, "transcode": 11}, True))
        self.assertGreaterEqual(endpoint_span(3300), 6600)
        self.assertEqual(endpoint_span(1200), 2499)
        self.assertEqual(qualification_capture_mib(6600), 889)
        self.assertEqual(rates(4, 17, 17, 300), ({"bridge": 17, "transcode": 17}, True))
        self.assertEqual(endpoint_span(5100), 10299)
        self.assertEqual(qualification_capture_mib(10200), 1339)
        with self.assertRaisesRegex(ValueError, "qualification budget"):
            qualification_capture_mib(10201)
        for bridge, transcode, duration in ((8, None, 10), (0, 8, 10), (1, 81, 10), (18, 2, 285)):
            with self.assertRaises(ValueError):
                rates(4, bridge, transcode, duration)

    def test_thirty_minute_balanced_workload_respects_class_and_capture_budgets(self):
        rates = SBC["per_class_rates"]
        self.assertEqual(rates(4, 2, 2, 1800), ({"bridge": 2, "transcode": 2}, True))
        self.assertEqual(endpoint_span(3600), 7299)
        self.assertEqual(qualification_capture_mib(7200), 964)
        with self.assertRaisesRegex(ValueError, "--seconds"):
            rates(4, 2, 2, 1801)
        with self.assertRaisesRegex(ValueError, "calls per class"):
            rates(4, 3, 2, 1800)

    def test_ng_counts_class_registration_and_drain_independently(self):
        responses = []
        for call, ingress, egress in (("a", 10, 30), ("b", 11, 31), ("c", 10, 30)):
            for operation, peer in (("offer", ingress), ("answer", egress), ("delete", None)):
                request = {"command": operation, "call-id": call}
                if peer is not None:
                    request["sdp"] = f"v=0\r\nc=IN IP4 192.168.57.{peer}\r\n"
                number = 2 * len(responses)
                responses.append((number, request, number + 1, {"result": "ok"}))
        expected = {"bridge": 2, "transcode": 1}
        ng = SBC["verify_ng_by_class"](responses, expected)
        self.assertEqual(ng["bridge"], {"offered": 2, "answered": 2, "deleted": 2, "remaining": 0})
        self.assertEqual(ng["transcode"], {"offered": 1, "answered": 1, "deleted": 1, "remaining": 0})
        with self.assertRaisesRegex(ValueError, "did not drain"):
            SBC["verify_ng_by_class"](responses[:-1], expected)
        with self.assertRaisesRegex(ValueError, "NG answer does not match"):
            wrong = responses.copy()
            frame, request, reply, result = wrong[1]
            wrong[1] = (frame, {**request, "sdp": request["sdp"].replace(".30", ".31")}, reply, result)
            SBC["verify_ng_by_class"](wrong, expected)

    def test_inspector_checks_capture_establishments_per_class(self):
        trace = []
        for ip, calls in (("192.168.57.10", 3), ("192.168.57.11", 2)):
            for index in range(calls):
                trace.extend([
                    f"{index}\t{ip}\t192.168.57.20\tcall{index}\t1\tINVITE\t",
                    f"{index + .010}\t192.168.57.20\t{ip}\tcall{index}\t1\t\t200",
                ])
        with patch("subprocess.check_output", return_value="\n".join(trace)):
            report = INSPECT["establishment"](Path("test.pcap"), {"pcma": 3, "pcma_g729": 2})
            self.assertEqual(report["pcma"]["p99_ms"], 10)
            self.assertEqual(report["pcma_g729"]["measured_cps"], 1)
            with self.assertRaisesRegex(RuntimeError, "pcma_g729"):
                INSPECT["establishment"](Path("test.pcap"), {"pcma": 3, "pcma_g729": 3})

    def test_media_fixture_extension_uses_complete_repetitions_and_exact_partial_tail(self):
        pcma = bytes(range(200)) * 80
        g729 = bytes(range(200)) * 10
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for directory in ("bridge", "transcode"):
                (root / directory).mkdir()
            for name in ("bridge/uac.alaw", "bridge/uas.alaw", "transcode/uac.alaw"):
                (root / name).write_bytes(pcma)
            (root / "transcode/uas.g729").write_bytes(g729)
            cwd = Path.cwd()
            try:
                os.chdir(root)
                with patch.dict(RTP["prepare_media"].__globals__, {"G729_FIXTURE_SHA256": sha256(g729).hexdigest()}):
                    RTP["prepare_media"](31)
                self.assertEqual((root / "bridge/uas.alaw").read_bytes(), pcma * 15 + pcma[:8000])
                self.assertEqual((root / "transcode/uas.g729").read_bytes(), g729 * 15 + g729[:1000])
            finally:
                os.chdir(cwd)

    def test_long_rtp_rejects_truncated_or_accelerated_media_and_long_gap(self):
        metrics = RTP["duration_metrics"]
        stream = (31000, b"ssrc")
        packets = {stream: dict.fromkeys(range(1500))}
        arrivals = {(side, 31000, stream): (0, 29.98, .021) for side in (True, False)}
        report = metrics(31000, 1, 30, packets, packets, arrivals)
        self.assertEqual(report["rtp_received_packets"], 1500)
        self.assertEqual(report["rtp_sent_min_seconds"], 29.98)
        for last, gap in ((20, .02), (29.98, .4)):
            with self.assertRaisesRegex(ValueError, "invalid sent RTP duration"):
                metrics(31000, 1, 30, packets, packets, {**arrivals, (True, 31000, stream): (0, last, gap)})
        with self.assertRaisesRegex(ValueError, "received RTP packet count"):
            metrics(31000, 1, 30, {stream: dict.fromkeys(range(1499))}, packets, arrivals)

    def test_long_audio_rejects_silence_that_aggregate_tone_sampling_would_miss(self):
        from types import SimpleNamespace
        valid = b"\xe8\x03\x18\xfc" * 800
        silence = bytes(2 * 1600)
        raw = valid * 50 + silence * 10 + valid * 90
        with patch("subprocess.run", return_value=SimpleNamespace(stdout=raw)):
            fraction = lambda *_: 1
            result = RTP["check_tone"](b"fixture", 8, 440, fraction)
            self.assertEqual(result["matched"], 140)
            with self.assertRaisesRegex(RuntimeError, "after 10.0 s"):
                RTP["check_tone"](b"fixture", 8, 440, fraction, continuous=True)

    def test_long_sip_counts_ack_to_bye_per_call(self):
        rows = []
        for ip in ("192.168.57.10", "192.168.57.11"):
            for index in (0, 1):
                call = f"call-{index}"
                rows.extend([
                    f"{index}\t{ip}\t192.168.57.20\t{call}\t1\tINVITE\t",
                    f"{index + .010}\t192.168.57.20\t{ip}\t{call}\t1\t\t200",
                    f"{index + .015}\t{ip}\t192.168.57.20\t{call}\t1\tACK\t",
                    f"{index + 31.6}\t{ip}\t192.168.57.20\t{call}\t2\tBYE\t",
                ])
        with patch("subprocess.check_output", return_value="\n".join(rows)):
            proof = INSPECT["establishment"](Path("fixture"), 2, 30)
            self.assertEqual(proof["pcma"]["min_sip_hold_seconds"], 31.585)
        with patch("subprocess.check_output", return_value="\n".join(rows[:-1])):
            with self.assertRaisesRegex(RuntimeError, "missing ACK or BYE"):
                INSPECT["establishment"](Path("fixture"), 2, 30)

    def test_generator_validates_both_rtp_legs_against_independent_totals(self):
        counts = {"bridge": 3, "transcode": 2}
        legs = RTP["CASES"]
        flows = {port: {n: dict.fromkeys(range(100)) for n in range(counts[scenario])}
                 for (scenario, _), (port, _, _, _) in legs.items()}
        traces = flows, {port: set(by_port) for port, by_port in flows.items()}, dict.fromkeys(flows, 0), {}
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for scenario in counts:
                (root / scenario).mkdir()
            for scenario, leg in legs:
                (root / scenario / f"{leg}.csv").write_text(
                    "SuccessfulCall(C);FailedCall(C);Retransmissions(C)\n"
                    f"{counts[scenario]};0;0\n", encoding="ascii")
            (root / "sipp-exits.tsv").write_text("".join(f"{s}/{l}\t0\n" for s, l in legs), encoding="ascii")
            (root / "mixed.pcap").write_bytes(b"simulated")
            cwd = Path.cwd()
            try:
                os.chdir(root)
                with patch.dict(RTP["main"].__globals__, {"capture_streams": lambda call_counts: traces}), patch("builtins.print"):
                    self.assertEqual(RTP["main"](3, 2), 0)
                    self.assertEqual(RTP["main"](3, 3), 1)
            finally:
                os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
