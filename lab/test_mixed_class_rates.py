import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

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
        for bridge, transcode, duration in ((8, None, 10), (0, 8, 10), (1, 81, 10), (8, 2, 151)):
            with self.assertRaises(ValueError):
                rates(4, bridge, transcode, duration)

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
                with patch.dict(RTP["main"].__globals__, {"capture_streams": lambda: traces}), patch("builtins.print"):
                    self.assertEqual(RTP["main"](3, 2), 0)
                    self.assertEqual(RTP["main"](3, 3), 1)
            finally:
                os.chdir(cwd)


if __name__ == "__main__":
    unittest.main()
