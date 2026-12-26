import hashlib
from pathlib import Path
import tempfile
import unittest

from audit_hybrid_evidence import verify_manifest


class ManifestTest(unittest.TestCase):
    def test_checks_content_and_unique_relative_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "status").write_bytes(b"PASS\n")
            manifest = root / "manifest.sha256"
            digest = hashlib.sha256(b"PASS\n").hexdigest()
            entry = f"{digest}  ./status\n"
            manifest.write_text(entry, encoding="utf-8")
            self.assertEqual(verify_manifest(root), {"status"})

            manifest.write_text(entry * 2, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "entrada de manifesto inválida"):
                verify_manifest(root)

            manifest.write_text(f"{digest}  ././status\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "entrada de manifesto inválida"):
                verify_manifest(root)

            manifest.write_text(entry, encoding="utf-8")
            (root / "status").write_bytes(b"FAIL\n")
            with self.assertRaisesRegex(ValueError, "SHA-256 divergente"):
                verify_manifest(root)
