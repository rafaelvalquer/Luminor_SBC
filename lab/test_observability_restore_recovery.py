import os
from pathlib import Path
import runpy
import tempfile
import unittest


class RestoreRecoveryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "pending"
        self.state.touch()
        self.recovery = runpy.run_path(str(Path(__file__).with_name("observability-restore-recovery.py")))
        globals_ = self.recovery["settle"].__globals__
        globals_["STATE"] = self.state
        globals_["parent_uuid"] = lambda _: "proof-volume"

    def item(self, name, replace):
        final = self.root / name
        reserve = self.root / f".restore-{name}"
        if replace:
            final.write_text(f"original {name}")
        reserve.write_text(f"new {name}")
        fingerprint = self.recovery["fingerprint"]
        return {"final": str(final), "reserve": str(reserve), "volume": "proof-volume",
                "original": fingerprint(final), "new": fingerprint(reserve)}

    def publish(self, item):
        final, reserve = Path(item["final"]), Path(item["reserve"])
        if item["original"] is None:
            reserve.rename(final)
        else:
            self.exchange(reserve, final, 2)

    def exchange(self, first, second, flags):
        self.assertEqual(flags, 2)
        spare = self.root / "controlled-test-exchange"
        os.rename(first, spare)
        os.rename(second, first)
        os.rename(spare, second)

    def settle(self, entries, committed):
        self.recovery["settle"]({"files": entries}, committed, self.exchange, lambda _: None)

    def test_rollback_reconciles_partial_publication_and_cleanup(self):
        swapped = self.item("swapped", True)
        self.publish(swapped)
        published = self.item("new-name", False)
        self.publish(published)
        untouched = self.item("untouched", True)
        already_clean = self.item("clean", True)
        Path(already_clean["reserve"]).unlink()

        self.settle([swapped, published, untouched, already_clean], False)
        self.assertFalse(self.state.exists())
        self.assertFalse(Path(published["final"]).exists())
        for entry in (swapped, untouched, already_clean):
            final = Path(entry["final"])
            self.assertEqual(self.recovery["fingerprint"](final), entry["original"])
        self.assertFalse(any(self.root.glob(".restore-*")))

    def test_commit_accepts_partial_cleanup(self):
        swap = self.item("swap", True)
        added = self.item("added", False)
        cleaned = self.item("cleaned", True)
        for entry in (swap, added, cleaned):
            self.publish(entry)
        Path(cleaned["reserve"]).unlink()

        self.settle([swap, added, cleaned], True)
        for entry in (swap, added, cleaned):
            self.assertEqual(self.recovery["fingerprint"](Path(entry["final"])), entry["new"])
        self.assertFalse(self.state.exists())
        self.assertFalse(any(self.root.glob(".restore-*")))

    def test_unknown_inode_preserves_all_files_and_guard(self):
        changed = self.item("changed", True)
        self.publish(changed)
        Path(changed["final"]).write_text("external modification")
        valid = self.item("valid", True)
        self.publish(valid)

        with self.assertRaisesRegex(RuntimeError, "unrecognized restore publication state"):
            self.settle([changed, valid], False)
        self.assertTrue(self.state.exists())
        self.assertEqual(Path(changed["final"]).read_text(), "external modification")
        self.assertEqual(self.recovery["fingerprint"](Path(valid["final"])), valid["new"])
        self.assertEqual(self.recovery["fingerprint"](Path(valid["reserve"])), valid["original"])


if __name__ == "__main__":
    unittest.main()
