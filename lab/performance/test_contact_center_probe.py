from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import contact_center_probe as probe


class ContactCenterTest(unittest.TestCase):
    def test_compiled_profile_has_four_independent_ingress_and_only_one_failover_group(self):
        profile = probe.profile()
        addresses = [trunk["address"] for trunk in profile["trunks"]]
        self.assertEqual(len(addresses), len(set(addresses)))
        self.assertEqual(len(profile["routes"]), 4)
        self.assertEqual([route.get("route_group") for route in profile["routes"]],
                         [None, "contact_center", None, None])
        self.assertEqual(profile["route_groups"]["contact_center"]["failover"],
                         {"retries": 1, "responses": [503]})
        with tempfile.TemporaryDirectory() as temp:
            path, out = (Path(temp) / name for name in ("profile.json", "opensips.cfg"))
            path.write_text(json.dumps(profile), encoding="utf8")
            compiler = probe.LAB.parent / "engines/opensips/compile-trunks.py"
            subprocess.run([sys.executable, "-B", str(compiler), str(path), "--out", str(out)],
                           check=True, capture_output=True)
            compiled = out.read_text(encoding="utf8")
            for address in (*addresses, probe.SBC):
                self.assertIn(address, compiled)

    def test_new_offer_preserves_peers(self):
        with patch.object(probe, "request", return_value={"calls": ["old", "new"]}):
            self.assertEqual(probe.new_session({"old"}), "new")
        for bad in ([], ["new"], ["old", "new", "unexpected"]):
            with (patch.object(probe, "request", return_value={"calls": bad}),
                  self.assertRaisesRegex(ValueError, "sessão NG independente")):
                probe.new_session({"old"})

    def test_cancel_correlates_outbound_branch_and_accepts_reordered_final_responses(self):
        lane = probe.Pending.__new__(probe.Pending)
        lane.caller = Mock(call_id="in")
        lane.peer = Mock()
        lane.ng_id, lane.egress, lane.egress_cseq = "ng", "egress", "8 INVITE"
        lane.invite = SimpleNamespace(fields={"via": "branch-correct"})
        lane.cseq, lane.branch = 1, "ingress-branch"
        lane.caller_final, lane.ack = Mock(), Mock()
        first = SimpleNamespace(status=487, fields={"cseq": "1 INVITE", "call-id": "in"})
        second = SimpleNamespace(status=200, fields={"cseq": "1 CANCEL", "call-id": "in"})
        matching = SimpleNamespace(fields={"via": "branch-correct"})
        with (patch.dict(probe.SIP, {"expect": Mock(return_value=matching)}),
              patch.object(probe.SIP["Message"], "receive", side_effect=(first, second))):
            result = lane.cancel()
        self.assertEqual((result["invite_sip"], result["cancel_sip"]), (487, 200))
        lane.ack.assert_called_once_with(first)
        lane.caller.send_request.assert_called_once_with("CANCEL", cseq=1, branch="ingress-branch")
        with patch.dict(probe.SIP, {"expect": Mock(return_value=SimpleNamespace(fields={"via": "wrong"}))}):
            with self.assertRaisesRegex(ValueError, "CANCEL egressivo"):
                lane.cancel()

    def test_accounting_keeps_sip_outcomes_separate(self):
        result = [{key: {"ingresso_sha256": f"{key}-{index}"} for key in probe.LANES} for index in range(2)]
        with (patch.object(probe, "check_namespace"),
              patch.object(probe, "wait_sessions"), patch.object(probe, "batch", side_effect=result)):
            summary = probe.drive(2)
        self.assertEqual([summary[name] for name in ("tentativas", "estabelecidas", "rejeitadas", "canceladas")],
                         [8, 4, 2, 2])


if __name__ == "__main__":
    unittest.main()
