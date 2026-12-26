import os
from pathlib import Path
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("check-p7-external-storage.sh")


class ExternalStoragePreflightTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        directory = Path(work.name)
        self.storage = directory / "observability"
        self.storage.mkdir()
        findmnt = directory / "findmnt"
        findmnt.write_text(
            '#!/bin/sh\n'
            'case "$5" in\n'
            '    /) printf "%s\\n" "$ROOT_DEVICE" ;;\n'
            '    /var/lib) printf "%s\\n" "$VAR_DEVICE" ;;\n'
            '    "$STORAGE")\n'
            '        [ "$4" = --mountpoint ] && [ -n "$STORAGE_MOUNT" ] || exit 1\n'
            '        printf "%s\\n" "$STORAGE_MOUNT" ;;\n'
            '    *) exit 2 ;;\n'
            'esac\n'
        )
        findmnt.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{directory}:{os.environ['PATH']}",
            "STORAGE": str(self.storage),
            "STORAGE_MOUNT": "259:7 ext4 / rw,relatime",
            "ROOT_DEVICE": "259:4",
            "VAR_DEVICE": "259:5",
        }

    def run_check(self, **variables):
        return subprocess.run(
            ["bash", str(SCRIPT), str(self.storage)],
            env={**self.env, **variables},
            capture_output=True,
            text=True,
            timeout=10,
        )

    def assert_blocked(self, result, reason):
        self.assertEqual(result.returncode, 1, result)
        self.assertIn("P7_EXTERNAL_STORAGE=BLOCKED", result.stderr)
        self.assertIn(reason, result.stderr)
        self.assertNotIn("P7_EXTERNAL_STORAGE=PASS", result.stdout)

    def test_accepts_distinct_writable_ext4(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result)
        self.assertIn("device=259:7", result.stdout)
        self.assertIn("P7_EXTERNAL_STORAGE=PASS", result.stdout)

    def test_rejects_missing_path(self):
        self.storage.rmdir()
        self.assert_blocked(self.run_check(), "Storage path does not exist")

    def test_rejects_unmounted_directory(self):
        self.assert_blocked(self.run_check(STORAGE_MOUNT=""), "exact storage mount")

    def test_rejects_wrong_type_read_only_and_bind_subdirectory(self):
        for mount in (
            "259:7 xfs / rw", "259:7 ext4 / ro,relatime", "259:7 ext4 /subdir rw"
        ):
            with self.subTest(mount=mount):
                self.assert_blocked(
                    self.run_check(STORAGE_MOUNT=mount), "writable ext4 filesystem root"
                )

    def test_rejects_same_device_as_root_or_var(self):
        for device in ("259:4", "259:5"):
            with self.subTest(device=device):
                self.assert_blocked(
                    self.run_check(STORAGE_MOUNT=f"{device} ext4 / rw"), "shares the device"
                )

    def test_rejects_invalid_or_ambiguous_device_lookup(self):
        for device in ("", "259:4\n259:6"):
            with self.subTest(device=device):
                self.assert_blocked(self.run_check(VAR_DEVICE=device), "Invalid device")
