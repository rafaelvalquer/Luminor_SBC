"""Verify the protected REGISTER attachment in a complete snapshot."""

import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


CAPTURE = runpy.run_path(str(Path(__file__).with_name("capture-unified-observability.py")))


@unittest.skipUnless(hasattr(os, "geteuid") and (os.geteuid(), os.getegid()) == (0, 0),
                     "REGISTER snapshots require root-owned fixtures")
class RegistrantCaptureTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.root = Path(directory)
        self.config = self.root / "etc"
        self.config.mkdir()
        self.target = self.root / "alpha"
        self.target.mkdir(mode=0o700)
        self.signaling = self.target / "opensips.cfg"
        self.marker = self.config / "registrant.enabled"
        self.bindings = self.config / "registrant-bindings.json"
        self.marker_text = CAPTURE["REGISTRANT_SELECTION"]
        self.artifact_line = CAPTURE["REGISTRANT_ARTIFACT_MARKER"] + b"\n"
        self.capture = CAPTURE["capture_registrant"]
        self.enterContext(patch.dict(self.capture.__globals__, {"ALPHA_CONFIG": self.config}))

    def select_registrant(self):
        self.signaling.write_bytes(self.artifact_line)
        self.marker.write_bytes(self.marker_text)
        self.marker.chmod(0o644)
        self.bindings.write_text("{}\n", encoding="ascii")
        self.bindings.chmod(0o644)

    def test_legacy_snapshot_omits_export(self):
        self.signaling.write_bytes(b"socket=udp:192.0.2.20:5060\n")
        with patch("subprocess.run") as run:
            self.capture(self.target)
        run.assert_not_called()
        self.assertEqual(list(self.target.iterdir()), [self.signaling])

    def test_managed_snapshot_refuses_partial_capture(self):
        self.select_registrant()
        with patch.dict(self.capture.__globals__, {"selected_media_pair": lambda: None}):
            with self.assertRaisesRegex(RuntimeError, "REGISTER requires a complete snapshot"):
                CAPTURE["capture"](self.target, self.root, {"rotation": None})

    def test_managed_snapshot_exports_to_a_private_attachment(self):
        self.select_registrant()
        attachment = self.target / CAPTURE["REGISTRANT_EXPORT_NAME"]
        snapshot_bindings = self.target / CAPTURE["REGISTRANT_BINDINGS_NAME"]
        selected_bindings = b'{"operator":{"registrar":"192.0.2.25:5060"}}\n'
        self.bindings.write_bytes(selected_bindings)

        def export(arguments, **options):
            self.assertEqual(arguments, [
                "/usr/bin/python3", "-IB", CAPTURE["REGISTRANT_HELPER"], "export",
                "--bindings", snapshot_bindings, attachment,
            ])
            self.assertEqual(options, {
                "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 60,
            })
            self.bindings.write_bytes(selected_bindings.replace(b".25", b".26"))
            self.assertEqual(snapshot_bindings.read_bytes(), selected_bindings)
            self.assertEqual(snapshot_bindings.stat().st_mode & 0o777, 0o600)
            attachment.write_bytes(b'{"registrations":[]}\n')
            attachment.chmod(0o600)
            return SimpleNamespace(returncode=0)

        with patch("subprocess.run", side_effect=export) as run:
            self.capture(self.target)
        run.assert_called_once()
        self.assertTrue(attachment.is_file())
        self.assertEqual(snapshot_bindings.read_bytes(), selected_bindings)
        self.assertEqual(snapshot_bindings.stat().st_mode & 0o777, 0o600)

    def test_declines_partial_or_noncanonical_selection(self):
        self.select_registrant()
        with patch("subprocess.run") as run:
            for artifact in (b"", self.artifact_line * 2, b" " + self.artifact_line,
                             self.artifact_line.replace(b"-v1", b"-v2")):
                with self.subTest(artifact=artifact):
                    self.signaling.write_bytes(artifact)
                    with self.assertRaisesRegex(RuntimeError, "REGISTER"):
                        self.capture(self.target)
            self.signaling.write_bytes(self.artifact_line)
            self.bindings.unlink()
            with self.assertRaisesRegex(RuntimeError, "incomplete local REGISTER selection"):
                self.capture(self.target)
            self.signaling.write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "incomplete local REGISTER selection"):
                self.capture(self.target)
        run.assert_not_called()

    def test_rejects_unprotected_inputs_and_export(self):
        self.select_registrant()
        with patch("subprocess.run") as run:
            for protected in (self.marker, self.bindings):
                with self.subTest(file=protected.name):
                    protected.chmod(0o666)
                    with self.assertRaisesRegex(RuntimeError, "invalid protected REGISTER file"):
                        self.capture(self.target)
                    protected.chmod(0o644)
        run.assert_not_called()
        attachment = self.target / CAPTURE["REGISTRANT_EXPORT_NAME"]
        attachment.write_bytes(b'{"registrations":[]}\n')
        attachment.chmod(0o644)
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, "invalid protected REGISTER file"):
                self.capture(self.target)

    def test_failed_export_is_rejected_even_if_it_created_a_file(self):
        self.select_registrant()
        attachment = self.target / CAPTURE["REGISTRANT_EXPORT_NAME"]
        attachment.write_bytes(b'{"registrations":[]}\n')
        attachment.chmod(0o600)
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=1)):
            with self.assertRaisesRegex(RuntimeError, "could not capture the protected REGISTER store"):
                self.capture(self.target)
        self.assertEqual((self.target / CAPTURE["REGISTRANT_BINDINGS_NAME"]).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
