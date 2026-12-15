import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest


RESTORE = Path(__file__).with_name("restore-unified-clean-debian.sh")
ARTIFACTS = (
    "backup.dump",
    "counts.txt",
    "initial-admin-password",
    "opensips.cfg",
    "profile.json",
    "revision.txt",
    "rtpengine.conf",
    "totp-key",
)


class UnifiedBackupPreflightTest(unittest.TestCase):
    def test_validates_exact_backup_before_restore(self):
        cases = {
            "complete": True,
            "missing from both backup and manifest": False,
            "missing from manifest": False,
            "duplicate manifest entry": False,
            "corrupt payload": False,
            "symlink to matching payload": False,
            "hard link to matching payload": False,
            "unlisted entry": False,
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for index, (case, valid) in enumerate(cases.items()):
                with self.subTest(case=case):
                    backup = root / str(index)
                    backup.mkdir(mode=0o700)
                    manifest = {}
                    for name in ARTIFACTS:
                        body = name.encode()
                        (backup / name).write_bytes(body)
                        manifest[name] = f"{hashlib.sha256(body).hexdigest()}  {name}\n"
                    secret = "totp-key"
                    artifact = backup / secret
                    extra = root / "original"
                    extra.write_bytes(secret.encode())
                    if case == "missing from both backup and manifest":
                        artifact.unlink()
                        del manifest[secret]
                    elif case == "missing from manifest":
                        del manifest[secret]
                    elif case == "duplicate manifest entry":
                        manifest[secret] += manifest[secret]
                    elif case == "corrupt payload":
                        artifact.write_bytes(b"changed")
                    elif case == "symlink to matching payload":
                        artifact.unlink()
                        artifact.symlink_to(extra)
                    elif case == "hard link to matching payload":
                        artifact.unlink()
                        artifact.hardlink_to(extra)
                    elif case == "unlisted entry":
                        (backup / "unexpected\nfile").touch()
                    (backup / "SHA256SUMS").write_text("".join(manifest.values()))
                    result = subprocess.run(
                        ["bash", str(RESTORE), "--verify-backup", str(backup)],
                        capture_output=True,
                        text=True,
                        timeout=10,
                    )
                    self.assertEqual(result.returncode == 0, valid, result.stderr)


if __name__ == "__main__":
    unittest.main()
