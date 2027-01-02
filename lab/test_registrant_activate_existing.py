"""Exercise local REGISTER activation against an isolated PostgreSQL fixture."""

import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch


ROOT = Path(__file__).resolve().parents[1]
ACTIVATE = runpy.run_path(ROOT / "installer/registrant-activate-existing.py")
GLOBALS = ACTIVATE["reserve"].__globals__
PROFILE = b'{ "trunks": [{"direction": "outbound", "transport": "udp"}] }\n'
BASELINE = b"socket=udp:192.168.56.20:5060\n"
BASELINE += ACTIVATE["PRE"]["MODULE_ANCHOR"] + ACTIVATE["PRE"]["PARAMETER_ANCHOR"]
CANDIDATE = ACTIVATE["PRE"]["stage_candidate"](BASELINE)
STATE = {
    "source_deployment": 1,
    "source_revision": 1,
    "token": "8" * 32,
    "source_sha": ACTIVATE["digest"](BASELINE),
    "profile_sha": ACTIVATE["digest"](PROFILE),
    "candidate_sha": ACTIVATE["digest"](CANDIDATE),
    "postgres_part_of_alpha": False,
}


class ActivationCapacityTests(unittest.TestCase):
    def test_accepts_exact_budget_and_rejects_one_slot_less(self):
        systemctl = Mock(return_value=SimpleNamespace(stdout=b"17\n"))
        sql = Mock(side_effect=["19", "18"])
        with patch.dict(GLOBALS, {"systemctl": systemctl, "sql": sql}):
            ACTIVATE["check_database_capacity"]()
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "18 conexões.*19 necessárias"):
                ACTIVATE["check_database_capacity"]()
        systemctl.assert_called_with("show", "-P", "TasksCurrent", ACTIVATE["SERVICE"])
        query = sql.call_args.args[0]
        self.assertIn("reserved_connections", query)
        self.assertIn("pid <> pg_backend_pid()", query)
        self.assertEqual(sql.call_args.kwargs["database"], "postgres")

    def test_rejects_missing_task_count_without_querying_postgres(self):
        sql = Mock()
        with patch.dict(GLOBALS, {"systemctl": Mock(return_value=SimpleNamespace(stdout=b"[not set]\n")),
                                  "sql": sql}):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "processos ativos"):
                ACTIVATE["check_database_capacity"]()
        sql.assert_not_called()

    def test_insufficient_capacity_does_not_prepare_or_reserve_transition(self):
        prepare, reserve = Mock(), Mock()
        refuse = Mock(side_effect=ACTIVATE["TransitionError"]("capacidade insuficiente"))
        with patch.dict(GLOBALS, {
            "prereqs": Mock(), "schema_files": Mock(), "drained": Mock(), "sip_ready": Mock(),
            "check_database_capacity": refuse, "create_journal": prepare, "reserve": reserve,
        }), patch.dict(ACTIVATE["PRE"], {
            "installed_launcher": Mock(), "read_root_file": Mock(return_value=BASELINE),
            "verify_source": Mock(return_value=(1, PROFILE)), "query_database": Mock(),
            "verify_agent_compiler": Mock(),
        }), patch("os.path.lexists", return_value=False):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "capacidade insuficiente"):
                ACTIVATE["begin"](Path("/schemas"), 1)
        prepare.assert_not_called()
        reserve.assert_not_called()

    def test_capacity_drop_during_transition_triggers_rollback(self):
        check_capacity = Mock(side_effect=[None, ACTIVATE["TransitionError"]("capacidade insuficiente")])
        finish, restore, systemctl = Mock(), Mock(), Mock()
        release = ROOT.resolve()
        temporary = Path(self.enterContext(TemporaryDirectory()))
        paths = {name: temporary / name for name in (
            "RELEASE_HELPER", "SIGNAL_POSTGRES", "ACTIVE_BINDINGS", "ACTIVE_PROFILE", "ACTIVE_MARKER")}

        with patch.dict(GLOBALS, {
            "prereqs": Mock(), "schema_files": Mock(), "drained": Mock(), "sip_ready": Mock(),
            "check_database_capacity": check_capacity, "create_journal": Mock(return_value={"release": str(release),
                "active_mode": 0o640, "active_gid": 0}), "reserve": Mock(return_value=2),
            "postgres_dropin": Mock(return_value=None), "postgres_part_of_alpha": Mock(return_value=False),
            "postgres_pid": Mock(return_value=b"101"), "run": Mock(), "sql": Mock(return_value="0"),
            "systemctl": systemctl, "new_file_contents": Mock(return_value=dict.fromkeys(paths.values(), b"")),
            "install_file": Mock(), "finish": finish, "restore": restore,
        }), patch.dict(ACTIVATE["PRE"], {
            "installed_launcher": Mock(), "read_root_file": Mock(return_value=BASELINE),
            "verify_source": Mock(return_value=(1, PROFILE)), "query_database": Mock(),
            "verify_agent_compiler": Mock(), "check_artifact": Mock(), "ALPHA_CURRENT": release,
        }), patch("os.path.lexists", return_value=False), \
                patch.dict(GLOBALS, paths):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "capacidade insuficiente"):
                ACTIVATE["begin"](Path("/schemas"), 1)
        systemctl.assert_not_called()
        finish.assert_not_called()
        restore.assert_called_once()


class TransitionRecoveryTests(unittest.TestCase):
    def test_does_not_restore_an_applied_registration_transition(self):
        with patch.dict(GLOBALS, {"operation": lambda _: [2, "applied", 2]}):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "não está em estado recuperável"):
                ACTIVATE["restore"]({**STATE, "group_existed": True})

    def test_absent_operation_requires_no_compensation(self):
        with patch.dict(GLOBALS, {"operation": lambda _: None}):
            ACTIVATE["restore"]({**STATE, "group_existed": True})

    def test_restore_reconciles_systemd_when_files_were_already_restored(self):
        systemctl = Mock()
        ready, restore_postgres, finish = Mock(), Mock(), Mock()
        with patch.dict(GLOBALS, {
            "operation": lambda _: [2, "applying", 2], "prepared_files": lambda: (BASELINE, CANDIDATE),
            "new_file_contents": lambda: {}, "systemctl": systemctl, "sip_ready": ready,
            "restore_postgres": restore_postgres, "finish": finish,
            "postgres_pid": lambda: b"101", "postgres_part_of_alpha": lambda: False,
            "run": lambda *args, **kwargs: subprocess.CompletedProcess(args, 2),
        }), patch.dict(ACTIVATE["PRE"], {"read_root_file": lambda *_: BASELINE}), \
                patch("os.path.lexists", return_value=False):
            ACTIVATE["restore"]({**STATE, "group_existed": True})
        self.assertIn(call("daemon-reload"), systemctl.mock_calls)
        self.assertIn(call("start", ACTIVATE["SERVICE"]), systemctl.mock_calls)
        self.assertIn(call("restart", ACTIVATE["API"]), systemctl.mock_calls)
        ready.assert_called_once_with()
        restore_postgres.assert_called_once_with({**STATE, "group_existed": True})
        finish.assert_called_once_with(2, "failed")

    def test_recovery_reconciles_postgres_link_around_the_api_restart(self):
        operations = Mock()
        state = {**STATE, "group_existed": True, "postgres_part_of_alpha": True}
        with patch.dict(GLOBALS, {
            "operation": lambda _: [2, "applying", 2], "prepared_files": lambda: (BASELINE, CANDIDATE),
            "new_file_contents": lambda: {}, "systemctl": operations.systemctl, "sip_ready": Mock(),
            "restore_postgres": operations.restore_postgres, "finish": operations.finish,
            "postgres_pid": lambda: b"101", "postgres_part_of_alpha": lambda: False,
            "set_postgres_dropin": operations.set_postgres_dropin,
        }), patch.dict(ACTIVATE["PRE"], {"read_root_file": lambda *_: BASELINE}), \
                patch("os.path.lexists", return_value=False):
            ACTIVATE["restore"](state)
        relevant = [event for event in operations.mock_calls if event in (
            call.set_postgres_dropin(ACTIVATE["PG_INDEPENDENT"]), call.systemctl("restart", ACTIVATE["API"]),
            call.restore_postgres(state), call.set_postgres_dropin(ACTIVATE["PG_PART_OF_ALPHA"]),
            call.finish(2, "failed"),
        )]
        self.assertEqual(relevant, [
            call.set_postgres_dropin(ACTIVATE["PG_INDEPENDENT"]), call.systemctl("restart", ACTIVATE["API"]),
            call.restore_postgres(state), call.set_postgres_dropin(ACTIVATE["PG_PART_OF_ALPHA"]),
            call.finish(2, "failed"),
        ])

    def test_already_detached_file_still_reloads_systemd_after_interruption(self):
        systemctl = Mock()
        with patch.dict(GLOBALS, {
            "postgres_dropin": lambda: ACTIVATE["PG_INDEPENDENT"], "postgres_part_of_alpha": lambda: False,
            "systemctl": systemctl,
        }):
            ACTIVATE["set_postgres_dropin"](ACTIVATE["PG_INDEPENDENT"])
        systemctl.assert_called_once_with("daemon-reload")

    def test_api_restart_detects_database_pid_change(self):
        systemctl = Mock()
        with patch.dict(GLOBALS, {
            "postgres_pid": Mock(side_effect=[b"101", b"102"]), "postgres_part_of_alpha": lambda: False,
            "systemctl": systemctl,
        }):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "PostgreSQL reiniciou"):
                ACTIVATE["restart_api_with_postgres_running"](b"101")
        systemctl.assert_has_calls([call("restart", ACTIVATE["API"]), call("is-active", "--quiet", ACTIVATE["API"])])

    def test_restore_reloads_postgres_even_when_access_files_match(self):
        state = {"pg_access": {path.name: [0, 0, 0o640] for path in (ACTIVATE["HBA"], ACTIVATE["IDENT"])}}
        sql = Mock(return_value="t")
        with patch.dict(GLOBALS, {"capture_access_file": lambda _: (b"baseline", [0, 0, 0o640]),
                                  "database_objects": lambda: ("f", "f"), "sql": sql}), \
                patch.dict(ACTIVATE["PRE"], {"read_root_file": lambda *_: b"baseline"}):
            ACTIVATE["restore_postgres"](state)
        sql.assert_called_once_with("SELECT pg_reload_conf();", database="postgres")

    def test_waits_for_broker_socket_before_marking_ready(self):
        fifo, editor = Mock(), Mock()
        fifo.lstat.return_value = SimpleNamespace(st_mode=stat.S_IFIFO)
        editor.lstat.side_effect = [FileNotFoundError(), SimpleNamespace(st_mode=stat.S_IFSOCK)]
        command = Mock(return_value=subprocess.CompletedProcess([], 0, b'{"ready":true}'))
        clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 1]), sleep=Mock())
        with patch.dict(GLOBALS, {"FIFO": fifo, "EDITOR_SOCKET": editor, "run": command, "time": clock}):
            ACTIVATE["broker_ready"]()
        clock.sleep.assert_called_once()
        command.assert_called_once()

    def test_invalid_recovery_identifier_is_refused(self):
        with self.assertRaisesRegex(ACTIVATE["TransitionError"], "Identificador inválido"):
            ACTIVATE["operation_label"]("not an operation")


@unittest.skipUnless(os.environ.get("LUMINOR_LAB_REGISTER_TRANSITION_PSQL"), "requires disposable PostgreSQL")
class TransitionLedgerTests(unittest.TestCase):
    @classmethod
    def sql(cls, statement, database="luminor_alpha"):
        if database != "luminor_alpha":
            raise AssertionError("unexpected fixture database")
        result = subprocess.run(
            [os.environ["LUMINOR_LAB_REGISTER_TRANSITION_PSQL"]],
            input=statement, text=True, capture_output=True, check=True, timeout=12,
        )
        return result.stdout.strip()

    @classmethod
    def setUpClass(cls):
        # The fixture launcher creates a fresh database; refuse to touch any pre-existing schema.
        if cls.sql("SELECT current_database(); SELECT to_regnamespace('luminor') IS NULL;") != (
            "registrant_transition_fixture\nt"
        ):
            raise AssertionError("requires the dedicated sterile fixture database")
        for version in (1, 4, 5, 6):
            migration = next((ROOT / "database/migrations").glob(f"{version:05d}_*.sql"))
            cls.sql(migration.read_text(encoding="utf-8").split("-- +goose Down", 1)[0])
        cls.sql(f"""
INSERT INTO luminor.configuration_revisions (description, profile, profile_sha256, opensips_config, opensips_sha256)
VALUES ('synthetic active baseline', decode('{PROFILE.hex()}','hex'), '{STATE["profile_sha"]}',
        convert_from(decode('{BASELINE.hex()}','hex'), 'UTF8'), '{STATE["source_sha"]}');
INSERT INTO luminor.configuration_validations (revision_id, result) VALUES (1, 'approved');
INSERT INTO luminor.configuration_deployments
    (revision_id, validation_id, operation, status, restart_authorized, finished_at)
VALUES (1, 1, 'publish', 'applied', true, CURRENT_TIMESTAMP);""")

    def test_reservation_failure_retry_and_success_preserve_original_profile(self):
        with patch.dict(GLOBALS, {"sql": self.sql}):
            first = ACTIVATE["reserve"](STATE, CANDIDATE)
            self.assertEqual(ACTIVATE["operation"](STATE)[:2], [first, "applying"])
            with self.assertRaises(ACTIVATE["TransitionError"]):
                ACTIVATE["reserve"](STATE, CANDIDATE)
            ACTIVATE["finish"](first, "failed")
            self.assertEqual(ACTIVATE["operation"](STATE)[1], "failed")
            state = {**STATE, "token": "a" * 32}
            second = ACTIVATE["reserve"](state, CANDIDATE)
            ACTIVATE["finish"](second, "applied")
            self.assertEqual(ACTIVATE["operation"](state)[1], "applied")
        rows = json.loads(self.sql("""
SELECT json_agg(json_build_array(r.id, encode(r.profile, 'hex'), r.opensips_sha256, d.status) ORDER BY r.id)
FROM luminor.configuration_revisions r JOIN luminor.configuration_deployments d ON r.id = d.revision_id;"""))
        self.assertEqual(rows, [
            [1, PROFILE.hex(), STATE["source_sha"], "applied"],
            [first, PROFILE.hex(), STATE["candidate_sha"], "failed"],
            [second, PROFILE.hex(), STATE["candidate_sha"], "applied"],
        ])
        self.assertEqual(self.sql("SELECT count(*) FROM luminor.audit_events WHERE event_type LIKE 'config.registrant.activation.%';"), "4")


if __name__ == "__main__":
    unittest.main()
