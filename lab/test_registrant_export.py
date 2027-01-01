"""Controls for the root-only REGISTER snapshot."""

import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0 and os.getegid() == 0,
                     "requires a root-owned REGISTER contract on Linux")
class RegistrantExportTest(unittest.TestCase):
    def setUp(self):
        self.repo = Path(__file__).resolve().parents[1]
        self.helper = self.repo / "installer/registrant.py"
        self.module = runpy.run_path(self.helper)
        self.export = self.module["export_records"]
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        self.contract = Path(workspace) / "bindings.json"
        self.destination = Path(workspace) / "registrant.json"
        self.endpoints = ["sip:192.168.56.30:5060", "192.168.56.20:5060", "192.168.56.20:5060"]
        self.contract.write_text(json.dumps({"operator_a": self.endpoints, "operator_b": self.endpoints}),
                                 encoding="utf-8")
        self.contract.chmod(0o644)

    def row(self, trunk, user, state=0):
        return [trunk, f"sip:{user}@registrar.lab", user, "synthetic value, with quotes \"x\"",
                120, self.endpoints[0], f"sip:{user}@{self.endpoints[1]}", f"udp:{self.endpoints[2]}", state, True]

    def export_rows(self, rows):
        with patch.dict(self.export.__globals__, {"psql": lambda *_: json.dumps(rows)}):
            self.export(self.destination, self.contract)

    def test_export_preserves_trunk_identity_when_peers_are_shared(self):
        rows = [self.row("operator_a", "alpha"), self.row("operator_b", "beta")]
        self.contract.chmod(0o600)
        self.export_rows(rows)
        exported = json.loads(self.destination.read_bytes())["registrations"]
        self.assertEqual([record["trunk"] for record in exported], ["operator_a", "operator_b"])
        self.assertEqual(exported[0]["password"], rows[0][3])
        self.assertEqual(stat.S_IMODE(self.destination.stat().st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            self.export_rows(rows)

    def test_exported_disabled_and_legacy_enabled_records_round_trip(self):
        self.export_rows([self.row("operator_a", "alpha"), self.row("operator_b", "beta", 1)])
        snapshot = json.loads(self.destination.read_bytes())
        self.assertNotIn("enabled", snapshot["registrations"][0])
        self.assertIs(snapshot["registrations"][1]["enabled"], False)

        profile = json.loads((self.repo / "engines/opensips/templates/p1-trunks.example.json").read_bytes())
        rows, bindings = self.module["rows_from_profile"](snapshot, profile)
        self.assertEqual([row[8] for row in rows], [0, 1])
        self.assertEqual(set(bindings), {"operator_a", "operator_b"})
        self.assertEqual(rows[1][3], snapshot["registrations"][1]["password"])

    def test_empty_registration_store_round_trips_only_with_empty_bindings(self):
        with self.assertRaisesRegex(self.module["ProvisionError"], "without a stored registration"):
            self.export_rows([])
        self.contract.write_text("{}\n", encoding="utf-8")
        self.export_rows([])
        self.assertEqual(json.loads(self.destination.read_bytes()), {"registrations": []})
        self.assertEqual(self.module["rows_from_profile"]({"registrations": []}, {"trunks": []}), ([], {}))

    def test_export_refuses_rows_that_disagree_with_the_contract(self):
        rows = [self.row("operator_a", "alpha"), self.row("operator_b", "beta")]
        rows[1][-3] = "udp:192.168.56.21:5060"
        with self.assertRaises(self.module["ProvisionError"]):
            self.export_rows(rows)
        self.assertFalse(self.destination.exists())

    def test_export_refuses_unrepresented_database_options(self):
        rows = [self.row("operator_a", "alpha"), self.row("operator_b", "beta")]
        rows[1][-1] = False
        with self.assertRaisesRegex(self.module["ProvisionError"], "outside the managed REGISTER profile"):
            self.export_rows(rows)
        self.assertFalse(self.destination.exists())

    def test_recovery_preflight_compares_endpoint_values(self):
        profile = self.repo / "engines/opensips/templates/p1-trunks.example.json"
        secret = self.destination
        secret.write_text(json.dumps({"registrations": [
            {"trunk": trunk, "aor": f"sip:{user}@registrar.lab", "username": user,
             "password": "fixture", "expiry": 120}
            for trunk, user in (("operator_a", "alpha"), ("operator_b", "beta"))
        ]}), encoding="utf-8")
        secret.chmod(0o600)
        expected = {"operator_b": ["sip:192.168.56.31:5060", *self.endpoints[1:]],
                    "operator_a": self.endpoints}
        self.contract.write_text(json.dumps(expected, indent=2), encoding="utf-8")
        args = [sys.executable, "-IB", self.helper, "--bindings", self.contract, "check", secret, profile]
        result = subprocess.run(args, capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(result.stdout), expected)
        expected["operator_b"][0] = "sip:192.168.56.32:5060"
        self.contract.write_text(json.dumps(expected), encoding="utf-8")
        result = subprocess.run(args, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 1)
        self.assertIn("profile differs from the saved REGISTER endpoints", result.stderr)
