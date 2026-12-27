import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bridge_config import make_layout
from p4_inventory import (ENV, HEALTH_PATH, HTTP_LIMIT, METRICS_LIMIT, METRICS_PATH, SESSIONS_PATH,
                          InventoryProbe, ManagementProbe, verify_health, verify_inventory, verify_metrics, wait_metrics)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.layout = make_layout("2x2", (0, 1, 2, 3))
        self.expected = {22230: {"shared", "first"}, 22231: {"shared", "second"}}
        self.payload = {
            "calls": ["first", "shared", "second", "shared"],
            "limit": 128,
            "limit_reached": False,
            "instances": [
                {"set_id": 43, "offset": 0, "count": 2, "limit": 64, "limit_reached": False},
                {"set_id": 44, "offset": 2, "count": 2, "limit": 64, "limit_reached": False},
            ],
        }

    def test_accepts_distinct_set_identity_when_call_id_is_shared(self):
        verify_inventory(self.payload, self.layout, self.expected)

    def test_accepts_empty_inventories_with_every_set_present(self):
        self.payload["calls"] = []
        for instance in self.payload["instances"]:
            instance.update(offset=0, count=0)
        verify_inventory(self.payload, self.layout, {port: set() for port in self.expected})

    def test_rejects_missing_set_in_either_inventory(self):
        with self.assertRaisesRegex(ValueError, "todas as portas"):
            verify_inventory(self.payload, self.layout, {22230: self.expected[22230]})
        del self.payload["instances"][1]
        with self.assertRaisesRegex(ValueError, "cardinalidade e os sets"):
            verify_inventory(self.payload, self.layout, self.expected)

    def test_rejects_reordered_set_offset_gap_truncation_or_session_swap(self):
        faults = {
            "reordered set": lambda data: data["instances"].reverse(),
            "offset gap": lambda data: data["instances"][1].update(offset=3),
            "truncated set": lambda data: data["instances"][1].update(limit_reached=True),
            "session swap": lambda data: data.update(calls=["second", "shared", "first", "shared"]),
        }
        for name, modify in faults.items():
            with self.subTest(name=name):
                payload = copy.deepcopy(self.payload)
                modify(payload)
                with self.assertRaisesRegex(ValueError, "diverge do NG"):
                    verify_inventory(payload, self.layout, self.expected)

    @patch("p4_inventory.AgentConnection")
    def test_agent_http_inventory_matches_ng_without_requiring_call_order(self, connector):
        response = connector.return_value.getresponse.return_value.__enter__.return_value
        response.status = 200
        alternate = {**self.payload, "calls": ["shared", "first", "shared", "second"]}
        response.read.return_value = json.dumps(alternate).encode()
        probe = InventoryProbe("luminorctl", self.layout, {ENV: "overridden"}, agent_socket="control.sock")
        self.assertEqual(probe.configured_env()[ENV], "43:22230,44:22231")
        with patch.object(probe, "query", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(self.payload))):
            probe.check("established", self.expected)
        connector.assert_called_once_with("control.sock")
        connector.return_value.request.assert_called_once_with("GET", "/v1/media/sessions")
        connector.return_value.close.assert_called_once()
        snapshot, = probe.evidence["snapshots"]
        self.assertEqual(snapshot["inventory"], self.payload)
        self.assertEqual(snapshot["agent"], {"status": 200, "inventory": alternate})

    @patch("p4_inventory.ManagementConnection")
    def test_management_rejects_oversized_inventory_response(self, connector):
        connection = connector.return_value.__enter__.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b" " * (HTTP_LIMIT + 1)
        probe = ManagementProbe()
        with self.assertRaisesRegex(ValueError, "excede o limite"):
            probe.request("GET", "/api/v1/media/sessions")
        connector.return_value.__exit__.assert_called_once()

    def test_management_rejects_partial_inventory_in_failure_response(self):
        probe = ManagementProbe()
        payload = {"error": "media sessions unavailable", "calls": ["partial"]}
        with patch.object(probe, "request", return_value=(503, payload)):
            with self.assertRaisesRegex(ValueError, "inventário incompleto"):
                probe.unavailable(self.layout[1], self.layout)
        self.assertNotIn("unavailable", probe.evidence)

    def test_metrics_verify_sets_and_aggregates(self):
        prefix = "luminor_sbc_rtpengine_"
        metrics = "\n".join(prefix + sample for sample in (
            "sessions 4", 'sessions_by_set{set_id="43"} 2',
            'sessions_by_set{set_id="44"} 2', 'relayed_packets_by_set_total{set_id="43"} 40',
            'relayed_packets_by_set_total{set_id="44"} 15',
        ))
        values = verify_metrics(metrics, {43: 2, 44: 2})
        self.assertEqual(values["relayed_packets_by_set"], {"43": 40, "44": 15})
        self.assertEqual(values["relayed_packets_sum"], 55)
        with self.assertRaisesRegex(ValueError, "agregado legado"):
            verify_metrics(metrics + "\n" + prefix + "relayed_packets_total 55", {43: 2, 44: 2})
        with self.assertRaisesRegex(ValueError, "soma por set"):
            verify_metrics(metrics.replace("sessions 4", "sessions 3"), {43: 2, 44: 2})
        with self.assertRaisesRegex(ValueError, "inventário NG"):
            verify_metrics(metrics, {43: 3, 44: 1})
        with self.assertRaisesRegex(ValueError, "duplicada"):
            verify_metrics(metrics + "\n" + prefix + 'sessions_by_set{set_id="43"} 2', {43: 2, 44: 2})

    @patch("p4_inventory.ManagementConnection")
    def test_management_reads_prometheus_text_with_bound(self, connector):
        connection = connector.return_value.__enter__.return_value
        response = connection.getresponse.return_value.__enter__.return_value
        response.status = 200
        response.read.return_value = b"# TYPE example gauge\nexample 4\n"
        self.assertEqual(ManagementProbe().request("GET", METRICS_PATH), (200, response.read.return_value.decode()))
        response.read.assert_called_once_with(METRICS_LIMIT + 1)

    def test_unavailable_requires_503_metrics_and_only_one_unreachable_set(self):
        probe = ManagementProbe()
        health = {"instances": [{"set_id": 43, "reachable": True}, {"set_id": 44, "reachable": False}]}
        replies = {SESSIONS_PATH: (503, {"error": "media sessions unavailable"}), HEALTH_PATH: (200, health)}
        metrics_replies = iter([(200, "stale"), (503, {"error": "media statistics unavailable"})])

        def request(method, path):
            return next(metrics_replies) if path == METRICS_PATH else replies[path]

        with patch.object(probe, "request", side_effect=request), patch("p4_inventory.time.sleep") as sleep:
            probe.unavailable(self.layout[1], self.layout)
            self.assertEqual(probe.evidence["unavailable"]["health"]["body"], health)
            self.assertEqual(probe.evidence["unavailable"]["metrics"]["status"], 503)
            sleep.assert_called_once()
        with self.assertRaisesRegex(ValueError, "inesperada no set 43"):
            verify_health(health, self.layout, unavailable=43)

    def test_management_reconciles_packet_totals_against_ng_at_rest(self):
        prefix = "luminor_sbc_rtpengine_"
        health = {"instances": [{"set_id": 43, "reachable": True}, {"set_id": 44, "reachable": True}]}
        empty = {**self.payload, "calls": [], "instances": [
            {**instance, "offset": 0, "count": 0} for instance in self.payload["instances"]
        ]}
        probe = InventoryProbe("luminorctl", self.layout, {})
        probe.management = ManagementProbe()
        probe.ng_packets = lambda: {"43": 5, "44": 0}
        replies = {SESSIONS_PATH: (200, empty), HEALTH_PATH: (200, health),
                   METRICS_PATH: (200, "\n".join(prefix + sample for sample in (
                       "sessions 0", 'sessions_by_set{set_id="43"} 0',
                       'sessions_by_set{set_id="44"} 0', 'relayed_packets_by_set_total{set_id="43"} 5',
                       'relayed_packets_by_set_total{set_id="44"} 0',
                   )))}
        with patch.object(probe.management, "request", side_effect=lambda method, path: replies[path]):
            empty_sets = {port: set() for port in self.expected}
            observed = probe.check_management("final", empty_sets)
            self.assertEqual(observed["metrics"]["ng_relayed_packets_by_set"], {"43": 5, "44": 0})
            probe.ng_packets = lambda: {"43": 0, "44": 5}
            with (patch("p4_inventory.wait_metrics", side_effect=lambda callback: wait_metrics(callback, timeout=0)),
                  self.assertRaisesRegex(ValueError, "contadores .* divergem do NG")):
                probe.check_management("final", empty_sets)

    @patch("p4_inventory.AgentConnection")
    def test_agent_fails_closed_on_http_503(self, connector):
        response = connector.return_value.getresponse.return_value.__enter__.return_value
        response.status = 503
        probe = InventoryProbe("luminorctl", self.layout, {}, agent_socket="control.sock")
        with patch.object(probe, "query", return_value=SimpleNamespace(returncode=0, stdout=json.dumps(self.payload))):
            with self.assertRaisesRegex(ValueError, "established: HTTP 503"):
                probe.check("established", self.expected)
        self.assertEqual(probe.evidence["snapshots"], [])
        connector.return_value.close.assert_called_once()
