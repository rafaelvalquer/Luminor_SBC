import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge_bracket import inspect


class BridgeBracketTest(unittest.TestCase):
    def test_caps_and_distinct_capture_windows_are_required(self):
        def capture(root, name, data):
            (root / name).write_bytes(data)
            return {"path": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        with TemporaryDirectory() as directory:
            root = Path(directory)
            samples = []
            for index, start in enumerate((1, 28, 56)):
                samples.append({
                    "start_epoch": start, "end_epoch": start + 2,
                    "first_at": start + 0.1, "last_at": start + 1.9,
                    "capture_file": capture(root, f"rtp-{index}.pcap", bytes([index])),
                    "forwarding_delay_by_direction_ms": {"forward": {"p99": 1}, "reverse": {"p99": 1}},
                })
            (root / "capture.log").write_text("0 packets dropped by kernel\n")
            result = {"metrics_row": {"caps_observed": 10}, "rtp_samples": samples,
                      "capture_file": capture(root, "capture.pcap", b"SIP"),
                      "window": {"start_epoch": 0, "end_epoch": 60}}
            with patch("bridge_bracket.load_round", side_effect=lambda *args: (result, 100, [])):
                self.assertEqual(inspect(root, 1000)["status"], "PASS_EXPLORATORIO")
                for diagnostic in ("bridge_engine_sched_diagnostic", "rtpengine_p6_diagnostic"):
                    result[diagnostic] = True
                    rejected = inspect(root, 1000)
                    self.assertEqual(rejected["status"], "REVISAR")
                    self.assertEqual(rejected["reasons"], [
                        "rodada com tracefs diagnóstico, inelegível para a fronteira de capacidade"
                    ])
                    del result[diagnostic]
                result["rtp_samples"] = samples[1:]
                missing = inspect(root, 1000)
                self.assertEqual(missing["status"], "REVISAR")
                self.assertEqual(missing["reasons"], ["trechos RTP sem amostra com hash e janela válidos: 1"])
                result["rtp_samples"] = samples
                del result["metrics_row"]["caps_observed"]
                samples[1] = samples[0].copy()
                report = inspect(root, 1000)
        self.assertEqual(report["status"], "REVISAR")
        self.assertTrue(any("CAPS" in reason for reason in report["reasons"]))
        self.assertTrue(any("duplicado" in reason for reason in report["reasons"]))
        self.assertTrue(any("sobreposição" in reason for reason in report["reasons"]))
