"""Check filesystem state transitions without running OpenSIPS."""

import fcntl
import os
from pathlib import Path
import runpy
import tempfile
import unittest

import routing_rotation_recovery as recovery


rename = runpy.run_path(str(Path(__file__).with_name("check-routing-live-rotation.py")))["rename"]


class RoutingRotationRecoveryTests(unittest.TestCase):
    def test_resume_keeps_old_and_new_bytes_and_refuses_second_controller(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            journal.write_bytes(b"old record\n")
            journal.chmod(0o640)
            prepared_stage = journal.with_suffix(".next.stage")
            prepared_stage.touch(mode=0o600)
            lock_path = journal.with_suffix(".rotation.lock")
            with lock_path.open("x") as lock:
                lock_path.chmod(0o600)
                fcntl.flock(lock, fcntl.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    recovery.resume(journal, "writer-1", rename, self.fail)
                self.assertFalse(journal.with_suffix(".next").exists())

            def lose_controller(predecessor):
                self.assertEqual(predecessor, recovery.identity(journal.with_suffix(".pending").stat()))
                journal.write_bytes(b"new record\n")
                raise RuntimeError("test interruption")

            with self.assertRaisesRegex(RuntimeError, "test interruption"):
                recovery.resume(journal, "writer-1", rename, lose_controller)
            self.assertFalse(prepared_stage.exists())
            with self.assertRaisesRegex(RuntimeError, "writer changed"):
                recovery.resume(journal, "writer-2", rename, self.fail)
            recovery.resume(journal, "writer-1", rename, lambda _: None)
            self.assertEqual(journal.read_bytes(), b"new record\n")
            self.assertEqual(journal.with_suffix(".sealed").read_bytes(), b"old record\n")
            recovery.resume(journal, "writer-1", rename, self.fail)

    def test_partial_predecessor_stays_pending(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            journal.write_bytes(b"partial record")
            journal.chmod(0o640)
            with self.assertRaisesRegex(RuntimeError, "partial journal"):
                recovery.resume(journal, "writer-1", rename, lambda _: None)
            self.assertFalse(journal.with_suffix(".sealed").exists())
            self.assertEqual(journal.with_suffix(".pending").read_bytes(), b"partial record")

    def test_refuses_an_inode_outside_manifest(self):
        manifest = {"predecessor": [7, 8], "successor": [7, 9]}
        with self.assertRaisesRegex(RuntimeError, "disagree"):
            recovery.classify({"active": (7, 9), "prepared": None, "pending": (7, 10), "sealed": None}, manifest)


if __name__ == "__main__":
    unittest.main()
