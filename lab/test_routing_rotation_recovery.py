"""Check filesystem state transitions without running OpenSIPS."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "installer"))
import journal_rotation_recovery as recovery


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

    def test_confirmed_cdr_frame_without_lf_can_be_sealed(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            original = b"frame bytes|@END!"
            journal.write_bytes(original)
            journal.chmod(0o640)
            with self.assertRaisesRegex(RuntimeError, "partial journal"):
                recovery.resume(journal, "writer-1", rename, lambda _: None)
            self.assertFalse(journal.with_suffix(".sealed").exists())
            with self.assertRaisesRegex(RuntimeError, "partial CDR"):
                journal.with_suffix(".pending").write_bytes(original[:-1])
                recovery.resume(journal, "writer-1", rename, lambda _: None, confirmed_cdr_frame=True)
            journal.with_suffix(".pending").write_bytes(original)
            recovery.resume(journal, "writer-1", rename, lambda _: None, confirmed_cdr_frame=True)
            self.assertEqual(journal.with_suffix(".sealed").read_bytes(), original)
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

    def test_cdr_archive_keeps_stream_and_is_not_expired_as_routing(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            journal.write_bytes(b"cdr record\n")
            journal.chmod(0o640)
            directory = Path(temp, "archive")
            directory.mkdir(mode=0o700)
            cursor = Path(temp, "cursor")
            cursor.touch(mode=0o600)
            rotation = recovery.resume(journal, "writer-1", rename, lambda _: None)
            rotation_id = rotation["id"]
            new_dev, new_ino = rotation["successor"]
            cursor.write_text(json.dumps({"Device": new_dev, "Inode": new_ino, "Offset": 0}))
            with self.assertRaisesRegex(RuntimeError, "invalid archive payload suffix"):
                recovery.archive(journal, cursor, directory, rotation_id, rename, payload_suffix=".json")
            receipt = recovery.archive(journal, cursor, directory, rotation_id, rename, payload_suffix=".cdr")
            self.assertEqual(receipt["payload_suffix"], ".cdr")
            payload = directory / f"{rotation_id}.cdr"
            self.assertEqual(payload.read_bytes(), b"cdr record\n")
            self.assertEqual(recovery.archive(journal, cursor, directory, rotation_id, rename,
                                              payload_suffix=".cdr"), receipt)
            with self.assertRaisesRegex(RuntimeError, "invalid archive receipt"):
                recovery.archive(journal, cursor, directory, rotation_id, rename)
            self.assertEqual(recovery.expire(journal, directory, 1, rename,
                                             now_ns=receipt["archived_at_ns"] + 2_000_000_000), [])
            self.assertTrue(payload.exists())
            self.assertFalse((directory / f"{rotation_id}.r1").exists())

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

    def test_expiry_keeps_the_original_directory_when_its_path_is_replaced(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            journal = root / "events"
            archive = root / "archive"
            mounted = root / "original"
            substitute = root / "substitute"
            rotation_id = "d" * 32
            name = f"{rotation_id}.r1"
            receipt = f"{rotation_id}.json"
            for (directory, record) in ((archive, b"original\n"), (substitute, b"substitute\n")):
                directory.mkdir(mode=0o700)
                payload = directory / name
                payload.write_bytes(record)
                payload.chmod(0o600)
                metadata = directory / receipt
                metadata.write_text(json.dumps({"rotation": {"id": rotation_id}, "bytes": len(record),
                                                "sha256": hashlib.sha256(record).hexdigest(),
                                                "archived_at_ns": 1}))
                metadata.chmod(0o600)
            archive_identity = recovery.identity(archive.stat())
            substitute_identity = recovery.identity(substitute.stat())
            self.assertEqual(archive_identity[0], substitute_identity[0])
            with self.assertRaisesRegex(RuntimeError, "directory changed"):
                recovery.expire(journal, archive, 10, rename, archive_identity=substitute_identity)
            self.assertTrue((archive / name).exists())

            original_lock = recovery.rotation_lock

            def replace_archive(path):
                archive.rename(mounted)
                substitute.rename(archive)
                return original_lock(path)

            with patch.object(recovery, "rotation_lock", side_effect=replace_archive):
                self.assertEqual(recovery.expire(journal, archive, 10, rename, now_ns=20_000_000_000,
                                                 journal_identity=recovery.identity(root.stat()), archive_identity=archive_identity), [rotation_id])
            self.assertFalse((mounted / name).exists())
            self.assertTrue((mounted / f"{rotation_id}.expired.json").exists())
            self.assertEqual((archive / name).read_bytes(), b"substitute\n")
            self.assertTrue((archive / receipt).exists())
            self.assertFalse((archive / f"{rotation_id}.expired.json").exists())

    def test_cdr_retention_preserves_recovery_artifacts_and_routing_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            journal = root / "events"
            archive = root / "archive"
            archive.mkdir(mode=0o700)
            data = b"fixture\n"
            ordinary, recovered, recovered_receipt, routing, expired = (letter * 32 for letter in "abcde")
            for rotation_id in (ordinary, recovered, recovered_receipt, routing, expired):
                suffix = ".r1" if rotation_id == routing else ".cdr"
                receipt_suffix = ".expired.json" if rotation_id in (recovered_receipt, expired) else ".json"
                receipt = archive / f"{rotation_id}{receipt_suffix}"
                facts = {"rotation": {"id": rotation_id}, "bytes": len(data), "archived_at_ns": 1,
                         "sha256": hashlib.sha256(data).hexdigest(), "payload_suffix": suffix}
                if receipt_suffix == ".expired.json":
                    facts["expired_at_ns"] = 2
                else:
                    payload = archive / f"{rotation_id}{suffix}"
                    payload.write_bytes(data)
                    payload.chmod(0o600)
                receipt.write_text(json.dumps(facts))
                receipt.chmod(0o600)
            # Preserve recovery evidence even if the marker cannot be validated.
            (archive / f"{recovered}.recovery.json").write_text("invalid marker")
            (archive / f"{recovered_receipt}.recovery.json").symlink_to(archive / "missing-marker")
            protected = {path: path.read_bytes() for path in archive.iterdir()
                         if path.name.startswith((recovered, recovered_receipt, routing)) and not path.is_symlink()}

            result = recovery.sweep_retention(journal, archive, 1, rename, receipt_max_age_seconds=1,
                                              now_ns=10_000_000_000, payload_suffix=".cdr")
            self.assertEqual(result, {"expired": [ordinary], "purged_receipts": [expired]})
            for path, contents in protected.items():
                self.assertEqual(path.read_bytes(), contents)
            self.assertTrue((archive / f"{recovered_receipt}.recovery.json").is_symlink())
            self.assertFalse((archive / f"{ordinary}.cdr").exists())
            self.assertTrue((archive / f"{ordinary}.expired.json").exists())
            with self.assertRaisesRegex(RuntimeError, "archive retention has expired"):
                recovery.archive(journal, root / "cursor", archive, ordinary, rename, payload_suffix=".cdr")

    def test_receipt_retention_waits_from_confirmed_removal_and_protects_other_receipts(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            archive = Path(temp, "archive")
            archive.mkdir(mode=0o700)
            second = 1_000_000_000
            fresh_payload, legacy, active, cdr, future, completed = (letter * 32 for letter in "abcdef")
            data = b"record\n"

            def receipt(rotation_id, *, expired=True, expires_at=None, suffix=".r1"):
                facts = {"rotation": {"id": rotation_id}, "bytes": len(data), "archived_at_ns": 5 * second,
                         "sha256": hashlib.sha256(data).hexdigest(), "payload_suffix": suffix}
                if expires_at is not None:
                    facts["expired_at_ns"] = expires_at
                path = archive / f"{rotation_id}{'.expired' if expired else ''}.json"
                path.write_text(json.dumps(facts))
                path.chmod(0o600)
                return path

            new = receipt(fresh_payload, expired=False)
            payload = archive / f"{fresh_payload}.r1"
            payload.write_bytes(data)
            payload.chmod(0o600)
            legacy_receipt = receipt(legacy)
            active_receipt = receipt(active, expires_at=6 * second)
            cdr_receipt = receipt(cdr, expires_at=6 * second, suffix=".cdr")
            future_receipt = receipt(future, expires_at=40 * second)
            old_receipt = receipt(completed, expires_at=10 * second)
            active_manifest = Path(temp, "events.rotation.json")
            active_manifest.write_text(json.dumps({"id": active}))
            active_manifest.chmod(0o600)

            def sweep(now):
                return recovery.sweep_retention(journal, archive, 10, rename,
                                                receipt_max_age_seconds=10, now_ns=now)

            self.assertEqual(recovery.expire(journal, archive, 10, rename, now_ns=14 * second), [])
            self.assertNotIn("expired_at_ns", recovery.read_manifest(legacy_receipt))
            self.assertEqual(sweep(20 * second), {"expired": [fresh_payload], "purged_receipts": [completed]})
            self.assertFalse(new.exists())
            self.assertFalse(payload.exists())
            self.assertFalse(old_receipt.exists())
            for path in (legacy_receipt, archive / f"{fresh_payload}.expired.json"):
                self.assertEqual(recovery.read_manifest(path)["expired_at_ns"], 20 * second)
            self.assertEqual(sweep(30 * second - 1), {"expired": [], "purged_receipts": []})
            self.assertEqual(sweep(30 * second), {"expired": [], "purged_receipts": [fresh_payload, legacy]})
            self.assertTrue(active_receipt.exists())
            self.assertTrue(cdr_receipt.exists())
            self.assertTrue(future_receipt.exists())
            with self.assertRaises(FileNotFoundError):
                recovery.archive(journal, Path(temp, "cursor"), archive, fresh_payload, rename)
            self.assertFalse(payload.exists())

    def test_expiration_shares_the_checkpoint_for_legacy_receipts_without_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp, "events")
            directory = Path(tmp, "archive")
            directory.mkdir(mode=0o700)
            for letter in "abc":
                rotation_id = letter * 32
                tombstone = directory / f"{rotation_id}.expired.json"
                tombstone.write_text(json.dumps({"rotation": {"id": rotation_id}, "archived_at_ns": 1,
                                                 "bytes": 7, "sha256": hashlib.sha256(b"record\n").hexdigest()}))
                tombstone.chmod(0o600)

            with patch.object(recovery, "sync_directory", wraps=recovery.sync_directory) as sync:
                self.assertEqual(recovery.expire(journal, directory, 10, rename, now_ns=20_000_000_000), [])
                sync.assert_called_once()
            before = {path.name: path.read_bytes() for path in directory.iterdir()}
            with patch.object(recovery, "sync_directory", side_effect=OSError("sync failed")):
                with self.assertRaisesRegex(OSError, "sync failed"):
                    recovery.sweep_retention(journal, directory, 10, rename, receipt_max_age_seconds=10,
                                             now_ns=20_000_000_000)
            self.assertEqual(before, {path.name: path.read_bytes() for path in directory.iterdir()})

    def test_receipt_retention_recovers_after_interrupted_stamp_and_unlink(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            archive = Path(temp, "archive")
            archive.mkdir(mode=0o700)
            rotation_id = "a" * 32
            second = 1_000_000_000
            data = b"record\n"
            payload = archive / f"{rotation_id}.r1"
            payload.write_bytes(data)
            payload.chmod(0o600)
            tombstone = archive / f"{rotation_id}.expired.json"
            tombstone.write_text(json.dumps({"rotation": {"id": rotation_id}, "bytes": len(data),
                                             "archived_at_ns": second, "sha256": hashlib.sha256(data).hexdigest()}))
            tombstone.chmod(0o600)

            def sweep(now, cut="none"):
                return recovery.sweep_retention(journal, archive, 10, rename,
                                                receipt_max_age_seconds=10, now_ns=now, cut=cut)

            def interrupt(phase, cut):
                if phase == cut:
                    raise RuntimeError("test interruption")

            with patch.object(recovery, "cut_at", side_effect=interrupt):
                with self.assertRaisesRegex(RuntimeError, "test interruption"):
                    sweep(20 * second, "expiry-receipt-written")
            self.assertNotIn("expired_at_ns", recovery.read_manifest(tombstone))
            self.assertFalse(payload.exists())
            self.assertEqual(sweep(30 * second), {"expired": [], "purged_receipts": []})
            self.assertEqual(recovery.read_manifest(tombstone)["expired_at_ns"], 30 * second)
            payload.write_bytes(data)
            payload.chmod(0o600)
            with self.assertRaisesRegex(RuntimeError, "invalid completed"):
                sweep(40 * second)
            self.assertTrue(payload.exists())
            self.assertTrue(tombstone.exists())
            payload.unlink()

            with patch.object(recovery, "cut_at", side_effect=interrupt):
                with self.assertRaisesRegex(RuntimeError, "test interruption"):
                    sweep(40 * second, "expiry-receipt-unlink")
            with patch.object(recovery, "sync_directory", wraps=recovery.sync_directory) as sync:
                self.assertEqual(sweep(41 * second), {"expired": [], "purged_receipts": []})
                sync.assert_called_once()
            self.assertFalse(tombstone.exists())

    def test_expiry_resumes_from_tombstone_without_expiring_current_or_active_rotation(self):
        with tempfile.TemporaryDirectory() as temp:
            journal = Path(temp, "events")
            directory = Path(temp, "archive")
            directory.mkdir(mode=0o700)
            old, fresh, guarded = ("a" * 32, "b" * 32, "c" * 32)
            for rotation_id, archived_at in ((old, 5_000_000_000), (fresh, 5_000_000_001), (guarded, 1)):
                payload = directory / f"{rotation_id}.r1"
                payload.write_bytes(b"fixture record\n")
                payload.chmod(0o600)
                receipt = directory / f"{rotation_id}.json"
                receipt.write_text(json.dumps({"rotation": {"id": rotation_id}, "bytes": 15,
                                               "sha256": hashlib.sha256(payload.read_bytes()).hexdigest(),
                                               "archived_at_ns": archived_at}))
                receipt.chmod(0o600)
            manifest = journal.with_suffix(".rotation.json")
            manifest.write_text(json.dumps({"id": guarded}))
            manifest.chmod(0o600)
            now = 15_000_000_000
            self.assertEqual(recovery.expire(journal, directory, 10, rename, now_ns=now - 1), [])
            with patch.object(recovery, "cut_at", side_effect=RuntimeError("test interruption")):
                with self.assertRaisesRegex(RuntimeError, "test interruption"):
                    recovery.expire(journal, directory, 10, rename, now_ns=now, cut="expiry-mark")
            self.assertTrue((directory / f"{old}.expired.json").exists())
            payload = directory / f"{old}.r1"
            self.assertTrue(payload.exists())
            payload.write_bytes(b"changed record\n")
            with self.assertRaisesRegex(RuntimeError, "verify archive"):
                recovery.expire(journal, directory, 10, rename, now_ns=now)
            self.assertTrue(payload.exists())
            payload.write_bytes(b"fixture record\n")
            self.assertEqual(recovery.expire(journal, directory, 10, rename, now_ns=now), [old])
            self.assertEqual(recovery.expire(journal, directory, 10, rename, now_ns=now), [])
            self.assertTrue((directory / f"{fresh}.r1").exists())
            self.assertTrue((directory / f"{guarded}.r1").exists())
            with self.assertRaisesRegex(RuntimeError, "expired"):
                recovery.archive(journal, Path(temp, "cursor"), directory, old, rename)
            tombstone = directory / f"{old}.expired.json"
            expired = recovery.read_manifest(tombstone)
            expired["sha256"] = "invalid"
            tombstone.write_text(json.dumps(expired))
            with self.assertRaisesRegex(RuntimeError, "invalid archive receipt"):
                recovery.expire(journal, directory, 10, rename, now_ns=now)


if __name__ == "__main__":
    unittest.main()
