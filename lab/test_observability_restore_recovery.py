import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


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

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "Linux pinned directory required")
    def test_ng_checker_receives_artifact_from_pinned_snapshot(self):
        restore = runpy.run_path(str(Path(__file__).with_name("restore-unified-observability.py")))
        check = restore["check_ng_artifact"]
        launcher = self.root / "launcher"
        launcher.write_text('#!/bin/sh\nset -eu\n'
                            '[ "$1" = --check-ng-identity-artifact ]\n'
                            '[ "$LUMINOR_B2B_NG_CONTEXT_IDENTITY" = 1 ]\n'
                            'awk \'END { exit (NR != 1) }\' "$2"\n'
                            'awk \'$0 == "# luminor-requires: b2b-ng-context-identity-v1" { found = 1 } '
                            'END { exit !found }\' "$2"\n')
        launcher.chmod(0o700)
        check.__globals__["NG_LAUNCHER"] = str(launcher)
        artifact = self.root / "opensips.cfg"
        artifact.write_text("# luminor-requires: b2b-ng-context-identity-v1\n")
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            check(Path(f"/proc/self/fd/{descriptor}") / artifact.name, True)
        finally:
            os.close(descriptor)

    def test_staged_signaling_uses_provisioned_w2_selection(self):
        restore = runpy.run_path(str(Path(__file__).with_name("restore-unified-observability.py")))
        journal_key = restore["CAPTURE"]["W2_JOURNAL_KEY"]
        deferred_key = restore["CAPTURE"]["W2_DEFERRED_KEY"]
        artifact = self.root / "opensips.cfg"
        journal = "/proof/rtcp-window/events.log"
        for capture_id, config, expected in (
            (271, {journal_key: journal, deferred_key: "1"}, (journal, "1")),
            (271, {journal_key: journal}, (journal, "0")),
            (None, {}, ("", "0")),
        ):
            with self.subTest(config=config), patch.dict(os.environ, {journal_key: "/wrong", deferred_key: "invalid"}), \
                    patch("subprocess.run") as run:
                restore["check_staged_signaling"](artifact, True, config, capture_id)
                self.assertEqual(run.call_args.args[0], [restore["NG_LAUNCHER"], "--check", str(artifact)])
                self.assertTrue(run.call_args.kwargs["check"])
                env = run.call_args.kwargs["env"]
                self.assertEqual((env[journal_key], env[deferred_key]), expected)
                self.assertEqual(env[restore["NG_VARIABLE"]], "1")

    @unittest.skipUnless(os.path.isdir("/proc/self/fd"), "Linux pinned directory required")
    def test_media_checkers_reopen_pinned_artifact_with_spool_stopped(self):
        restore = runpy.run_path(str(Path(__file__).with_name("restore-unified-observability.py")))
        check = restore["check_restore_artifact"]
        launcher = self.root / "launcher"
        launcher.write_text('#!/bin/sh\nset -eu\n'
                            'case "$1" in\n'
                            '  --check-media-m3-offline-artifact) format=m3 parameter=media_audio_codec ;;\n'
                            '  --check-media-mf1-offline-artifact) format=mf1 parameter=media_offer_refusal ;;\n'
                            '  *) exit 1 ;;\n'
                            'esac\n'
                            '[ "$LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL" = /proof/rtcp-window/events.log ]\n'
                            '[ "$LUMINOR_RTCP_W2_DEFERRED" = 1 ]\n'
                            'case "$2" in /proc/self/fd/[0-9]*) ;; *) exit 1 ;; esac\n'
                            '[ "$(awk \'END { print NR }\' "$2")" = 4 ]\n'
                            '[ "$(awk -v key="$parameter" \'index($0, key) { n++ } END { print n }\' "$2")" = 1 ]\n'
                            'printf "%s\\n" "$format"\n'
                            'printf "%s\\n" "$format" >> "${0%/*}/verified-formats"\n')
        launcher.chmod(0o700)
        check.__globals__["NG_LAUNCHER"] = str(launcher)
        artifact = self.root / "opensips.cfg"
        artifact.write_text('# luminor-requires: media-observation-m3\n'
                            'modparam("rtp_relay", "media_audio_codec", 1)\n'
                            '# luminor-requires: media-offer-refusal-mf1\n'
                            'modparam("rtp_relay", "media_offer_refusal", 1)\n')
        descriptor = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            check(Path(f"/proc/self/fd/{descriptor}") / artifact.name, False, {
                restore["CAPTURE"]["W2_JOURNAL_KEY"]: "/proof/rtcp-window/events.log",
                restore["CAPTURE"]["W2_DEFERRED_KEY"]: "1",
            }, 271)
        finally:
            os.close(descriptor)
        self.assertEqual((self.root / "verified-formats").read_text().splitlines(), ["m3", "mf1"])

    def test_committed_m3_restore_rechecks_reader_after_interruption(self):
        restore = runpy.run_path(str(Path(__file__).with_name("restore-unified-observability.py")))
        check = restore["check_media_recovery"]
        with patch("subprocess.check_output", return_value="m2\n") as run:
            check({}, True)
            check({"media_codec_history": True}, False)
            run.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "m3-compatible spool"):
                check({"media_codec_history": True}, True)
        with patch("subprocess.check_output", side_effect=["m3\n", "m3\n"]) as run:
            with self.assertRaisesRegex(RuntimeError, "mf1-compatible spool"):
                check({"media_codec_history": True, "media_offer_refusal_history": True}, True)
            self.assertEqual([call.args[0][-1] for call in run.call_args_list],
                             ["media-observation-format", "media-offer-refusal-format"])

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

    def test_dual_rollback_resumes_after_cut_between_media_files(self):
        signaling = self.item("opensips.cfg", True)
        primary = self.item("rtpengine.conf", True)
        standard = self.item("rtpengine-standard.conf", True)
        self.publish(signaling)
        self.publish(primary)
        entries = (signaling, primary, standard)

        def cut_after_primary(final):
            if final.name == "rtpengine.conf":
                raise RuntimeError("fixture rollback cut")

        with self.assertRaisesRegex(RuntimeError, "fixture rollback cut"):
            self.recovery["settle"]({"files": entries}, False, self.exchange, lambda _: None,
                                    after_rollback_exchange=cut_after_primary)
        self.assertTrue(self.state.exists())
        self.assertEqual(self.recovery["fingerprint"](Path(signaling["final"])), signaling["new"])
        self.assertEqual(self.recovery["fingerprint"](Path(primary["final"])), primary["original"])
        self.assertEqual(self.recovery["fingerprint"](Path(standard["final"])), standard["original"])

        self.settle(entries, False)
        for entry in entries:
            self.assertEqual(self.recovery["fingerprint"](Path(entry["final"])), entry["original"])
        self.assertFalse(self.state.exists())
        self.assertFalse(any(self.root.glob(".restore-*")))

    def test_discards_only_individually_reserved_files(self):
        token = "2fc8ddc2-0977-4cf9-ada4-7458dcf42459"
        final = self.root / "existing"
        final.write_text("original")
        reserve = self.root / f".restore-{token}-0"
        reserve.write_text("p")
        reserve.chmod(0o600)
        foreign = self.root / ".restore-someone-else"
        foreign.write_text("keep me")
        before = self.recovery["fingerprint"](final)
        state = {"token": token, "files": [{
            "final": str(final), "reserve": str(reserve), "volume": "proof-volume",
            "original": before, "owner": (os.getuid(), os.getgid(), 0o640),
        }]}

        self.recovery["discard_preparation"](state, lambda _: None)
        self.assertEqual(self.recovery["fingerprint"](final), before)
        self.assertEqual(foreign.read_text(), "keep me")
        self.assertFalse(reserve.exists())
        self.assertFalse(self.state.exists())

    def test_unknown_preparation_target_preserves_partial_files(self):
        token = "2fc8ddc2-0977-4cf9-ada4-7458dcf42459"
        final = self.root / "externally-created"
        final.touch()
        reserve = self.root / f".restore-{token}-0"
        reserve.touch(mode=0o600)
        state = {"token": token, "files": [{
            "final": str(final), "reserve": str(reserve), "volume": "proof-volume",
            "original": None, "owner": (os.getuid(), os.getgid(), 0o640),
        }]}
        with self.assertRaisesRegex(RuntimeError, "target changed"):
            self.recovery["discard_preparation"](state, lambda _: None)
        self.assertTrue(reserve.exists())
        self.assertTrue(self.state.exists())

    def test_record_write_does_not_replace_without_a_successor(self):
        with tempfile.TemporaryDirectory(dir="/dev/shm") as directory:
            before = Path(directory) / "record"
            self.recovery["atomic_write"](before, b"preparing", lambda _: None)
            with self.assertRaises(FileExistsError):
                self.recovery["atomic_write"](before, b"wrong", lambda _: None)
            self.assertEqual(before.read_bytes(), b"preparing")
            successor = Path(directory) / "successor"
            self.recovery["atomic_write"](before, b"prepared", lambda _: None, successor)
            self.assertEqual(before.read_bytes(), b"prepared")
            self.assertFalse(successor.exists())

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
