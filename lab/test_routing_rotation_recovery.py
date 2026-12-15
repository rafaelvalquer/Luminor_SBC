"""Check filesystem state transitions without running OpenSIPS."""

import fcntl
import json
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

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

    def test_archive_needs_successor_checkpoint_and_keeps_receipt_by_rotation(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            journal.write_bytes(b"old record\n")
            journal.chmod(0o640)
            directory = Path(temp, "archive")
            directory.mkdir(mode=0o700)
            cursor = Path(temp, "cursor")
            cursor.touch(mode=0o600)
            first = recovery.resume(journal, "writer-1", rename, lambda _: None)
            old_dev, old_ino = first["predecessor"]
            cursor.write_text(json.dumps({"Device": old_dev, "Inode": old_ino, "Offset": 0}))
            with self.assertRaisesRegex(RuntimeError, "checkpoint"):
                recovery.archive(journal, cursor, directory, first["id"], rename)
            self.assertFalse(any(directory.iterdir()))
            self.assertTrue(journal.with_suffix(".sealed").exists())
            new_dev, new_ino = first["successor"]
            cursor.write_text(json.dumps({"Device": new_dev, "Inode": new_ino, "Offset": 0}))
            receipt = recovery.archive(journal, cursor, directory, first["id"], rename)
            self.assertEqual(receipt["bytes"], 11)
            self.assertFalse(journal.with_suffix(".sealed").exists())
            journal.write_bytes(b"second record\n")
            second = recovery.resume(journal, "writer-1", rename, lambda _: None)
            self.assertNotEqual(first["id"], second["id"])
            self.assertEqual(recovery.archive(journal, cursor, directory, first["id"], rename), receipt)
            self.assertTrue(journal.with_suffix(".sealed").exists())
            (directory / f'{first["id"]}.r1').write_bytes(b"wrong archive\n")
            with self.assertRaisesRegex(RuntimeError, "verify archive"):
                recovery.archive(journal, cursor, directory, first["id"], rename)
            self.assertTrue(journal.with_suffix(".sealed").exists())

    def test_missing_archive_after_unlink_preserves_manifest_and_blocks_rotation(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            journal.write_bytes(b"old record\n")
            journal.chmod(0o640)
            directory = Path(temp, "archive")
            directory.mkdir(mode=0o700)
            cursor = Path(temp, "cursor")
            cursor.touch(mode=0o600)
            facts = recovery.resume(journal, "writer-1", rename, lambda _: None)
            device, inode = facts["successor"]
            cursor.write_text(json.dumps({"Device": device, "Inode": inode, "Offset": 0}))

            def interrupt(phase, cut):
                if phase == cut:
                    raise RuntimeError("test interruption after unlink")

            with patch.object(recovery, "cut_at", interrupt):
                with self.assertRaisesRegex(RuntimeError, "test interruption"):
                    recovery.archive(journal, cursor, directory, facts["id"], rename, "archive-unlink")
            self.assertFalse(journal.with_suffix(".sealed").exists())
            (directory / f'{facts["id"]}.r1').unlink()
            with self.assertRaises(FileNotFoundError):
                recovery.archive(journal, cursor, directory, facts["id"], rename)
            self.assertEqual(recovery.read_manifest(journal.with_suffix(".rotation.json")), facts)
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                recovery.resume(journal, "writer-1", rename, self.fail)


if __name__ == "__main__":
    unittest.main()
