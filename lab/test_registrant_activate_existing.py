"""Exercise local REGISTER activation against an isolated PostgreSQL fixture."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch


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
}


class TransitionRecoveryTests(unittest.TestCase):
    def test_does_not_restore_an_applied_registration_transition(self):
        with patch.dict(GLOBALS, {"operation": lambda _: [2, "applied", 2]}):
            with self.assertRaisesRegex(ACTIVATE["TransitionError"], "não está em estado recuperável"):
                ACTIVATE["restore"](STATE)

    def test_absent_operation_requires_no_compensation(self):
        with patch.dict(GLOBALS, {"operation": lambda _: None}):
            ACTIVATE["restore"](STATE)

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
