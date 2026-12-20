"""Negative controls for the Ryzen AUTO forwarding proof."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ryzen_auto_probe as probe


class AutoEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.root = Path(self.sandbox.name)
        self.process = self.root / "123"
        self.process.mkdir()
        self.binary = self.process / "exe"
        self.binary.write_bytes(b"fake media")
        self.log = self.root / "rtpengine.log"
        self.command = self.process / "cmdline"
        self.command.write_bytes(b"/bin/rtpengine\0--table=-1\0")
        self.log.write_text(probe.AUTO_DECISION + "\n", encoding="utf8")

    def evidence(self):
        with patch.object(probe, "require_kernel_absent"):
            return probe.auto_identity(self.binary, self.log, 123, self.root)

    def test_requires_log_and_userspace_argument(self):
        self.assertEqual(self.evidence()["table"], -1)
        self.command.write_bytes(b"/bin/rtpengine\0--table=42\0")
        with self.assertRaisesRegex(ValueError, "tabela userspace"):
            self.evidence()
        self.command.write_bytes(b"/bin/rtpengine\0--table=-1\0--table=42\0")
        with self.assertRaisesRegex(ValueError, "tabela userspace"):
            self.evidence()
        self.command.write_bytes(b"/bin/rtpengine\0--table=-1\0--no-fallback\0")
        with self.assertRaisesRegex(ValueError, "no-fallback"):
            self.evidence()
        self.command.write_bytes(b"/bin/rtpengine\0--table=-1\0")
        self.log.write_text("RTPengine AUTO: userspace fallback: no dedicated kernel table configured\n")
        with self.assertRaisesRegex(ValueError, "Log não comprova"):
            self.evidence()

    def test_requires_process_binary_identity(self):
        other = self.root / "other"
        other.write_bytes(self.binary.read_bytes())
        with patch.object(probe, "require_kernel_absent"):
            with self.assertRaisesRegex(ValueError, "binário RTPengine pareado"):
                probe.auto_identity(other, self.log, 123, self.root)

    def test_policy_check_normalizes_line_endings(self):
        source = self.root / "policy.py"
        source.write_bytes(b"policy\r\n")
        expected = hashlib.sha256(b"policy\n").hexdigest()
        self.assertEqual(probe.read_pinned(source, expected), b"policy\n")
        source.write_bytes(b"other\n")
        with self.assertRaisesRegex(ValueError, "política divergente"):
            probe.read_pinned(source, expected)


if __name__ == "__main__":
    unittest.main()
