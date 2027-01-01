"""Local REGISTER broker contract and FIFO regressions."""

from contextlib import nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "installer"))
SPEC = importlib.util.spec_from_file_location("registrant_admin", REPO / "installer/registrant-admin.py")
broker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(broker)


class RegisterAdminTest(unittest.TestCase):
    def setUp(self):
        self.trunk = {"id": "operator", "direction": "outbound", "address": "registrar.lab", "port": 5060}
        self.profile = {"listener": "192.168.56.20", "trunks": [self.trunk],
                        "resolved_endpoints": {"registrar.lab": "192.168.56.30"}}
        self.body = {"user": "extension", "auth_user": "unique-auth", "password": "test fixture, \"quoted\"", "expiry": 60}
        self.row = broker.new_row(self.profile, self.trunk, self.body)
        self.bindings = ["sip:192.168.56.30:5060", "192.168.56.20:5060", "192.168.56.20:5060"]

    def runtime(self, row, state="REGISTERED_STATE", enabled=None):
        aor, contact, registrar = broker.coordinates(row)
        if enabled is None:
            enabled = row[8] == 0
        return {"Registrant": {"AOR": aor, "binding": contact, "registrar": registrar,
                               "state": state, "enabled": "yes" if enabled else "no"}}

    def public_row(self, row):
        return [*row[:3], None, *row[4:]]

    def test_ports_and_id_preserved_and_password_never_returned(self):
        self.assertEqual(broker.coordinates(self.row), ("sip:extension@registrar.lab",
                         "sip:extension@192.168.56.20:5060", "sip:192.168.56.30:5060"))
        detail = broker.response(self.row, self.runtime(self.row))
        self.assertEqual(detail, {"available": True, "configured": True, "user": "extension",
                                  "auth_user": "unique-auth", "expiry": 60, "status": "registered", "enabled": True})
        self.assertNotIn(self.body["password"], json.dumps(detail))
        unmatched = self.row.copy()
        unmatched[0] = "sip:192.168.56.31:5060"
        self.assertEqual(broker.response(self.row, self.runtime(unmatched))["status"], "unknown")

    def test_omitted_password_preserved_when_setting_expiry(self):
        body = {k: v for k, v in self.body.items() if k != "password"}
        body["expiry"] = 120
        self.assertEqual(broker.new_row(self.profile, self.trunk, body, self.row)[3], self.row[3])
        with self.assertRaises(broker.RequestError):
            broker.new_row(self.profile, self.trunk, body)

    def test_first_registration_does_not_replace_an_existing_account(self):
        with (patch.object(broker, "lock", return_value=nullcontext()),
              patch.object(broker, "recover_pending"),
              patch.object(broker, "configured_trunk", return_value=(self.profile, self.trunk, self.bindings)),
              patch.object(broker, "stored_row", return_value=self.row),
              patch.object(broker, "save_row") as save,
              patch.object(broker, "mi") as mi):
            with self.assertRaises(broker.RequestError) as conflict:
                broker.put_registration("operator", self.body | {"password": "replacement", "create_only": True})
            self.assertEqual(conflict.exception.code, 409)
            save.assert_not_called()
            mi.assert_not_called()

    def test_disable_retains_credentials_and_omission_preserves_state(self):
        body = {"user": "extension", "auth_user": "unique-auth", "expiry": 60}
        disabled = broker.new_row(self.profile, self.trunk, body | {"enabled": False}, self.row)
        self.assertEqual(disabled, [*self.row[:8], 1])
        self.assertEqual(broker.new_row(self.profile, self.trunk, body, disabled), disabled)
        self.assertEqual(broker.new_row(self.profile, self.trunk, body | {"enabled": True}, disabled), self.row)
        with self.assertRaises(broker.RequestError):
            broker.new_row(self.profile, self.trunk, body | {"enabled": 0}, self.row)

    def test_disabled_reload_requires_matching_database_and_engine_state(self):
        disabled = [*self.row[:8], 1]
        observed = self.runtime(disabled)
        self.assertEqual(broker.response(disabled, observed)["status"], "disabled")
        self.assertFalse(broker.response(disabled, observed)["enabled"])
        self.assertEqual(broker.response(self.row, observed)["status"], "unknown")
        for database, runtime in [(self.row, observed), (disabled, self.runtime(self.row))]:
            with (patch.object(broker, "stored_row", return_value=self.public_row(database)),
                  patch.object(broker, "mi", side_effect=[runtime])):
                with self.assertRaises(broker.RuntimeUnavailable):
                    broker.reload_and_confirm(disabled, observed)
        with (patch.object(broker, "stored_row", return_value=self.public_row(disabled)),
              patch.object(broker, "mi", side_effect=[{}, observed]) as mi):
            self.assertEqual(broker.reload_and_confirm(disabled, self.runtime(self.row)), observed)
            self.assertEqual([call.args[0] for call in mi.call_args_list], ["reg_disable", "reg_list"])

    def test_aor_change_and_oversized_expiry_are_rejected(self):
        with self.assertRaises(broker.RequestError) as identity:
            broker.new_row(self.profile, self.trunk, self.body | {"user": "other"}, self.row)
        self.assertEqual(identity.exception.code, 409)
        with self.assertRaises(broker.RequestError):
            broker.new_row(self.profile, self.trunk, self.body | {"expiry": 3601})

    def test_only_selected_identity_is_reloaded(self):
        current = self.row.copy()
        current[5] = 120
        with (patch.object(broker, "lock", nullcontext),
              patch.object(broker, "recover_pending"),
              patch.object(broker, "start_pending"),
              patch.object(broker, "clear_pending"),
              patch.object(broker, "configured_trunk", return_value=(self.profile, self.trunk, self.bindings)),
              patch.object(broker, "stored_row", side_effect=[self.row, self.public_row(current)]),
              patch.object(broker, "save_row") as write,
              patch.object(broker, "mi", side_effect=[self.runtime(self.row), {}, self.runtime(current), {}]) as mi):
            result = broker.put_registration("operator", {"user": "extension", "auth_user": "unique-auth", "expiry": 120})
        write.assert_called_once_with(current, "update")
        self.assertEqual(result["status"], "registered")
        self.assertEqual(result["expiry"], 120)
        self.assertEqual(mi.call_args_list[1].args, ("reg_reload", broker.coordinates(current)))

    def test_mi_error_restores_prior_credentials(self):
        with (patch.object(broker, "lock", nullcontext),
              patch.object(broker, "recover_pending"),
              patch.object(broker, "start_pending"),
              patch.object(broker, "clear_pending"),
              patch.object(broker, "configured_trunk", return_value=(self.profile, self.trunk, self.bindings)),
              patch.object(broker, "stored_row", side_effect=[self.row, self.public_row(self.row)]),
              patch.object(broker, "save_row") as write,
              patch.object(broker, "mi", side_effect=[self.runtime(self.row), broker.RuntimeUnavailable(), {}, self.runtime(self.row), {}])):
            with self.assertRaises(broker.RequestError) as error:
                broker.put_registration("operator", self.body | {"password": "new"})
        self.assertEqual(error.exception.code, 503)
        self.assertEqual(write.call_args_list[-1].args, (self.row, "update"))

    def test_new_registration_reverted_without_disrupting_existing_rows(self):
        with (patch.object(broker, "lock", nullcontext),
              patch.object(broker, "recover_pending"),
              patch.object(broker, "start_pending"),
              patch.object(broker, "clear_pending"),
              patch.object(broker, "configured_trunk", return_value=(self.profile, self.trunk, self.bindings)),
              patch.object(broker, "stored_row", side_effect=[None, self.row]),
              patch.object(broker, "save_row") as write,
              patch.object(broker, "mi", side_effect=[None, broker.RuntimeUnavailable(), None]) as mi):
            with self.assertRaises(broker.RequestError):
                broker.put_registration("operator", self.body)
        self.assertEqual([call.args[1] for call in write.call_args_list], ["insert", "rollback_insert"])
        self.assertTrue(all(len(call.args) == 2 for call in mi.call_args_list))

    def test_recovery_removes_registration_left_only_in_runtime(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "pending.json"
            with (patch.object(broker, "PENDING", path),
                  patch.object(broker, "stored_row", side_effect=[None, self.row]),
                  patch.object(broker, "mi", side_effect=[self.runtime(self.row), {}, None]) as mi,
                  patch.object(broker, "rewrite_binding") as rewrite):
                broker.start_pending("operator", self.bindings, broker.coordinates(self.row))
                self.assertNotIn(self.body["password"], path.read_text())
                broker.recover_pending()
            self.assertFalse(path.exists())
        self.assertEqual(mi.call_args_list[1].args, ("reg_reload",))
        rewrite.assert_called_once_with("operator", self.bindings, False)

    def test_status_awaits_new_attempt_after_settings_change(self):
        result = self.runtime(self.row)
        entry = result["Registrant"]
        entry["last_register_sent"] = "previous"
        with (patch.dict(broker.CONFIRMING, {"operator": (broker.coordinates(self.row), "previous")}, clear=True)):
            self.assertEqual(broker.response(self.row, result)["status"], "pending")
            entry["last_register_sent"] = "current"
            self.assertEqual(broker.response(self.row, result)["status"], "registered")

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "requires root-owned configuration")
    def test_applied_profile_requires_matching_live_artifact(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            artifact = folder / "opensips.cfg"
            artifact.write_bytes(b"safe SIP artifact")
            reported = json.dumps([hashlib.sha256(artifact.read_bytes()).hexdigest(), json.dumps(self.profile)])
            with patch.object(broker, "BASE", folder), patch.object(broker, "psql", return_value=reported) as pg:
                self.assertEqual(broker.active_profile(), self.profile)
                self.assertIn("'pending'", pg.call_args.args[1])
                artifact.write_bytes(b"another SIP artifact")
                with self.assertRaises(broker.RuntimeUnavailable):
                    broker.active_profile()


    def test_status_read_does_not_select_credential(self):
        with patch.object(broker, "psql", return_value="[]") as pg:
            self.assertIsNone(broker.stored_row("operator", include_secret=False))
        self.assertNotIn("r.password", pg.call_args.args[1])
        self.assertIn("r.username, NULL", pg.call_args.args[1])


    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "requires a privileged Linux FIFO")
    def test_fifo_wire_format_against_private_socket_directory(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            fifo = folder / "registrant-mi.fifo"
            os.mkfifo(fifo, 0o600)
            with patch.object(broker, "MI_FIFO", fifo):
                def peer():
                    with fifo.open("rb", buffering=0) as request:
                        frame = request.readline()
                    opening, reply, raw = frame.split(b":", 2)
                    result = json.loads(raw)
                    assert opening == b"" and result["method"] == "reg_list"
                    assert set(result["params"]) == {"aor", "contact", "registrar"}
                    with (folder / reply.decode()).open("w") as stream:
                        json.dump({"jsonrpc": "2.0", "id": 1, "result": self.runtime(self.row)}, stream)
                thread = threading.Thread(target=peer, daemon=True)
                thread.start()
                try:
                    reply = broker.mi("reg_list", broker.coordinates(self.row))
                finally:
                    thread.join(timeout=2)
            self.assertEqual(reply, self.runtime(self.row))
            self.assertEqual(list(folder.iterdir()), [fifo])


if __name__ == "__main__":
    unittest.main()
