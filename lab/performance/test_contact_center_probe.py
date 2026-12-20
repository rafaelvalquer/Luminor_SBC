from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import contact_center_probe as probe


class Clock:
    def __init__(self, oversleep_ns=0):
        self.now = 100_000_000_000
        self.oversleep_ns = oversleep_ns

    def monotonic_ns(self):
        return self.now

    def sleep(self, seconds):
        self.now += round(seconds * 1_000_000_000) + self.oversleep_ns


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


    def test_paced_bursts_use_absolute_deadlines_and_separate_observed_rates(self):
        clock = Clock()
        starts = []

        def batch():
            index = len(starts)
            starts.append(clock.now)
            clock.now += 200_000_000 + 10_000_000 * (index % 3)
            return {key: {"ingresso_sha256": f"{key}-{index}"} for key in probe.LANES}

        with (patch.object(probe, "check_namespace"), patch.object(probe, "wait_sessions"),
              patch.object(probe, "batch", side_effect=batch), patch.object(probe, "time", clock)):
            result = probe.drive(20, period_ms=500)
        self.assertEqual(starts, [100_000_000_000 + index * 500_000_000 for index in range(20)])
        self.assertEqual(result["duracao_s"], 10)
        self.assertEqual(result["tentativas"], 80)
        self.assertEqual(result["estabelecidas"], 40)
        self.assertEqual(result["cadencia"]["tipo"], "rajadas_periodicas")
        self.assertEqual(result["cadencia"]["tentativas_por_s"], 8)
        self.assertEqual(result["cadencia"]["estabelecimentos_por_s"], 4)
        self.assertEqual([row["duracao_ms"] for row in result["cadencia"]["rajadas"][:3]], [200, 210, 220])

    def test_paced_series_stops_before_admitting_a_late_burst(self):
        clock = Clock(oversleep_ns=30_000_000)
        with patch.object(probe, "time", clock), patch.object(probe, "batch") as batch:
            with self.assertRaisesRegex(ValueError, "Rajada 2 perdeu"):
                probe.paced_batches(20, 500)
        batch.assert_called_once()

    def test_paced_series_stops_after_batch_overruns_its_window(self):
        clock = Clock()

        def slow_batch():
            clock.sleep(.501)

        with patch.object(probe, "time", clock), patch.object(probe, "batch", side_effect=slow_batch) as batch:
            with self.assertRaisesRegex(ValueError, "Rajada 1 terminou"):
                probe.paced_batches(20, 500)
        batch.assert_called_once()

    def test_rejects_short_or_unbounded_paced_window_before_namespace_setup(self):
        for rounds, period in ((19, 500), (13, 5000), (30, 349)):
            with (patch.object(probe, "check_namespace") as namespace,
                  self.assertRaises(ValueError)):
                probe.drive(rounds, period_ms=period)
            namespace.assert_not_called()


if __name__ == "__main__":
    unittest.main()
