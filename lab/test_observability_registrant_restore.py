"""Protect the immutable REGISTER input used to provision a clean restore target."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from lab import test_observability_capture_contract as fixtures


RESTORE = fixtures.RESTORE
CAPTURE = RESTORE["CAPTURE"]
MARKER = b"# luminor-requires: registrant-unix-v1\n"
NAME = RESTORE["REGISTRANT_EXPORT_NAME"]
BINDINGS = RESTORE["REGISTRANT_BINDINGS_NAME"]
FIRST = {"trunk": "provider-a", "aor": "sip:100@192.0.2.2", "username": "100",
         "password": "test fixture only", "expiry": 300}
SECOND = {**FIRST, "trunk": "provider-b", "aor": "sip:200@192.0.2.3"}
ENDPOINTS = {"provider-a": ["sip:192.0.2.2:5060", "192.0.2.20:5060", "192.0.2.20:5060"],
             "provider-b": ["sip:192.0.2.3:5060", "192.0.2.20:5060", "192.0.2.20:5060"]}


@unittest.skipUnless(os.geteuid() == 0 and os.getegid() == 0, "requires root-owned REGISTER fixtures")
class RegistrantRestoreTests(unittest.TestCase):
    def test_snapshot_export_requires_the_marker_and_authenticated_private_file(self):
        verify = RESTORE["verified_snapshot_manifest"]
        commit = "a" * 40
        export_name = f"alpha/{NAME}"
        for marker, export, bindings, expected in (
            (False, False, False, None),
            (True, True, True, None),
            (True, False, False, "selection differ"),
            (False, True, True, "selection differ"),
            (True, True, False, "selection differ"),
            (True, False, True, "selection differ"),
        ):
            with self.subTest(marker=marker, export=export, bindings=bindings), TemporaryDirectory() as path:
                root = Path(path)
                (root / "alpha").mkdir(mode=0o700)
                files = {f"alpha/{name}": b"fixture\n" for name in CAPTURE["alpha_files"](None)}
                files["alpha/COMMIT"] = commit.encode("ascii")
                if marker:
                    files["alpha/opensips.cfg"] = MARKER
                if export:
                    files[export_name] = b"{}"
                if bindings:
                    files[f"alpha/{BINDINGS}"] = b"{}"
                fixture = fixtures.ObservabilitySnapshotManifestTest()
                digest, counts = fixture.make_snapshot(root, None, files)
                with patch.dict(CAPTURE, {"alpha_commit": lambda: root / commit / "COMMIT"}):
                    if expected:
                        with self.assertRaisesRegex(RuntimeError, expected):
                            verify(root, digest, "fixture")
                        continue
                    self.assertEqual(verify(root, digest, "fixture")[:2], (counts, set()))
                    if not export:
                        continue
                    secret = root / export_name
                    secret.write_bytes(b'{"registrations":[]}')
                    with self.assertRaisesRegex(RuntimeError, "checksum mismatch"):
                        verify(root, digest, "fixture")
                    secret.write_bytes(files[export_name])
                    secret.chmod(0o644)
                    with self.assertRaisesRegex(RuntimeError, "invalid snapshot entry"):
                        verify(root, digest, "fixture")

    def test_destination_export_matches_canonical_records_before_restore(self):
        verify = RESTORE["verify_registrant_destination"]
        with TemporaryDirectory() as path:
            root = Path(path)
            active = root / "active.cfg"
            saved = root / "snapshot.cfg"
            for artifact in (active, saved):
                artifact.write_bytes(MARKER)
            export = root / NAME
            data = json.dumps({"registrations": [FIRST, SECOND]}).encode("ascii")
            export.touch(mode=0o600)
            export.write_bytes(data)
            saved_bindings = root / BINDINGS
            saved_bindings.touch(mode=0o600)
            saved_bindings.write_text(json.dumps(ENDPOINTS))
            local = root / "local"
            local.mkdir(mode=0o700)
            local_bindings = local / BINDINGS
            local_bindings.touch(mode=0o644)
            local_bindings.chmod(0o644)
            local_bindings.write_text(json.dumps(ENDPOINTS, sort_keys=True))
            authenticated = {file.name: hashlib.sha256(file.read_bytes()).hexdigest() for file in (export, saved_bindings)}

            def write_export(destination, records=(SECOND, FIRST)):
                self.assertEqual(destination.parent.stat().st_mode & 0o777, 0o700)
                destination.touch(mode=0o600)
                destination.write_text(json.dumps({"registrations": records}, sort_keys=True))

            with patch.dict(CAPTURE, {"ALPHA_CONFIG": local, "registrant_selected": lambda: True}):
                with patch.dict(CAPTURE, {"export_registrant": write_export}):
                    verify(active, saved, authenticated)
                    with self.assertRaisesRegex(RuntimeError, "differs from its authenticated checksum"):
                        verify(active, saved, {**authenticated, NAME: "0" * 64})
                with patch.dict(CAPTURE, {"export_registrant": lambda out: write_export(out, (FIRST,))}):
                    with self.assertRaisesRegex(RuntimeError, "differs from the provisioned destination"):
                        verify(active, saved, authenticated)
                with patch.dict(CAPTURE, {"export_registrant": lambda out: write_export(out, (FIRST | {"enabled": True}, SECOND))}):
                    verify(active, saved, authenticated)
                with patch.dict(CAPTURE, {"export_registrant": lambda out: write_export(out, (FIRST | {"enabled": False}, SECOND))}):
                    with self.assertRaisesRegex(RuntimeError, "differs from the provisioned destination"):
                        verify(active, saved, authenticated)
                local_bindings.write_text(json.dumps({**ENDPOINTS, FIRST["trunk"]: ["changed"] * 3}))
                no_export = Mock()
                with patch.dict(CAPTURE, {"export_registrant": no_export}):
                    with self.assertRaisesRegex(RuntimeError, "endpoints differ from the provisioned destination"):
                        verify(active, saved, authenticated)
                    no_export.assert_not_called()
            no_export = Mock()
            with patch.dict(CAPTURE, {"registrant_selected": lambda: False, "export_registrant": no_export}):
                with self.assertRaisesRegex(RuntimeError, "installed REGISTER selection"):
                    verify(active, saved, authenticated)
                no_export.assert_not_called()

    def test_preinstallation_verifies_manifest_and_both_registrant_inputs(self):
        verify = RESTORE["authenticated_registrant_input"]
        with TemporaryDirectory() as path:
            root = Path(path)
            (root / "alpha").mkdir(mode=0o700)
            files = {
                "alpha/opensips.cfg": MARKER,
                f"alpha/{NAME}": json.dumps({"registrations": [FIRST, SECOND]}).encode("ascii"),
                f"alpha/{BINDINGS}": json.dumps(ENDPOINTS).encode("ascii"),
            }
            fixture = fixtures.ObservabilitySnapshotManifestTest()
            digest, _ = fixture.make_snapshot(root, None, files)
            verify(root, digest)
            with self.assertRaisesRegex(RuntimeError, "manifest hash mismatch"):
                verify(root, "0" * 64)
            for name, original in files.items():
                with self.subTest(file=name):
                    (root / name).write_bytes(original + b"\n")
                    with self.assertRaisesRegex(RuntimeError, "checksum"):
                        verify(root, digest)
                    (root / name).write_bytes(original)

    def test_interrupted_restore_checks_selection_of_recoverable_artifact(self):
        recover = RESTORE["check_signaling_recovery"]
        globals_ = recover.__globals__
        with TemporaryDirectory() as path:
            root = Path(path)
            original = root / "old.cfg"
            candidate = root / "new.cfg"
            original.write_bytes(MARKER)
            candidate.write_bytes(b"legacy\n")
            validate = Mock()
            with patch.dict(CAPTURE, {"ALPHA_CONFIG": root, "registrant_selected": lambda: True}), \
                    patch.dict(globals_, {
                        "recoverable_file": lambda state, destination, committed: candidate if committed else original,
                        "check_restore_artifact": Mock(),
                        "check_staged_signaling": validate,
                    }):
                recover({"files": []}, False, False, {}, None)
                validate.assert_called_once_with(original, False, {}, None)
                with self.assertRaisesRegex(RuntimeError, "installed REGISTER selection"):
                    recover({"files": []}, False, True, {}, None)
