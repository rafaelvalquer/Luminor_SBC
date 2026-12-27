import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bridge_config import make_layout
from p4_inventory import ENV, HTTP_LIMIT, InventoryProbe, ManagementProbe, verify_inventory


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
                probe.unavailable(self.layout[1])
        self.assertNotIn("unavailable", probe.evidence)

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
