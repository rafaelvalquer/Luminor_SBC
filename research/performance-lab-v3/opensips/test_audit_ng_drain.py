import json
from pathlib import Path
import tempfile
import unittest

from audit_ng_drain import audit


class AuditNgDrainTest(unittest.TestCase):
    def test_residual_requires_call_id_and_control_count_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stats = {"totaloffercount": 1, "totalanswercount": 1, "totaldeletecount": 0}
            result = {
                "ng_final": {"currentstatistics": {"sessionsown": 1}, "controlstatistics": stats},
                "drain": {"ng_calls_after_bye": 1},
            }
            (root / "result.json").write_text(json.dumps(result), encoding="utf-8")
            log = root / "rtpengine.log"
            lines = [
                "[2.000000] INFO: [a]: [control] Received command 'answer'\n",
                "[1.000000] INFO: [a]: [control] Received command 'offer'\n",
                "[1.100000] INFO: [a]: [control] Replying to 'offer'\n",
                "[2.100000] INFO: [a]: [control] Replying to 'answer'\n",
            ]
            log.write_text("".join(lines), encoding="utf-8")
            report = audit(root)
            self.assertTrue(report["counts_agree"])
            self.assertEqual(report["longest_request_gap"]["seconds"], 1)

            log.write_text("".join(lines[:2] + lines[3:]), encoding="utf-8")
            report = audit(root)
            self.assertEqual(report["answered_without_observed_delete"], 1)
            self.assertFalse(report["counts_agree"])

            lines[2] = lines[2].replace("[a]", "[unexpected]")
            log.write_text("".join(lines), encoding="utf-8")
            self.assertFalse(audit(root)["counts_agree"])

    def test_empty_log_does_not_correlate_zero_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "result.json").write_text(json.dumps({
                "ng_final": {"currentstatistics": {"sessionsown": 0}},
                "drain": {"ng_calls_after_bye": 0},
            }), encoding="utf-8")
            (root / "rtpengine.log").touch()
            self.assertFalse(audit(root)["counts_agree"])
