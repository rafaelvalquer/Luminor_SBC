"""Snapshot scope, publisher identity and manifest checks for RTCP W2."""

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


LAB = Path(__file__).resolve().parent
CAPTURE = runpy.run_path(str(LAB / "capture-unified-observability.py"))
RESTORE = runpy.run_path(str(LAB / "restore-unified-observability.py"))
MAINTENANCE = runpy.run_path(str(LAB.parent / "installer/journal-maintenance.py"))


class ObservabilityCaptureContractTest(unittest.TestCase):
    def test_deferred_selector_must_match_both_provisioned_files(self):
        selector = CAPTURE["W2_DEFERRED_KEY"]
        compiler = "LUMINOR_OBSERVABILITY_NODE=fixture\n"
        compiler += f"{CAPTURE['W2_JOURNAL_KEY']}=/lab/rtcp-window/events.log\n"
        publisher = ("LUMINOR_CDR_NODE=fixture\nLUMINOR_RTCP_CAPTURE_ID=271\n"
                     "LUMINOR_RTCP_PUBLISHER_UID=100\nLUMINOR_RTCP_PUBLISHER_GID=101\n")
        with TemporaryDirectory() as root, patch("pwd.getpwnam", return_value=SimpleNamespace(pw_uid=100)), \
                patch("grp.getgrnam", return_value=SimpleNamespace(gr_gid=101)):
            directory = Path(root)
            settings = MAINTENANCE["settings"]
            read = lambda path, *_: path.read_bytes()
            tools = {"BASE": directory, "STATES": {"rtcp-window": directory}, "read_private": read}
            compiler_file = directory / "observability-compiler.env"
            publisher_file = directory / "rtcp-w2.env"
            with patch.dict(settings.__globals__, {"read_private": read}):
                for compiler_value, publisher_value in (("", ""), ("1", "1"), ("1", ""), ("", "1"), ("1", "0")):
                    with self.subTest(compiler=compiler_value, publisher=publisher_value):
                        compiler_file.write_text(compiler + (f"{selector}={compiler_value}\n" if compiler_value else ""))
                        publisher_file.write_text(publisher + (f"{selector}={publisher_value}\n" if publisher_value else ""))
                        config = settings(compiler_file)
                        if compiler_value == publisher_value:
                            self.assertEqual(CAPTURE["w2_capture_id"](config, tools), 271)
                        else:
                            with self.assertRaisesRegex(RuntimeError, "selection differs"):
                                CAPTURE["w2_capture_id"](config, tools)
                for invalid in (compiler + f"{selector}=0\n", f"{selector}=1\n",
                                compiler + f"{selector}=1\n{selector}=1\n",
                                compiler + f"{selector}_UNKNOWN=1\n"):
                    compiler_file.write_text(invalid)
                    with self.assertRaises(RuntimeError):
                        settings(compiler_file)

    def test_selects_only_provisioned_streams_and_locks_capture(self):
        with TemporaryDirectory() as root, patch("pwd.getpwnam", return_value=SimpleNamespace(pw_uid=100)), \
                patch("grp.getgrnam", return_value=SimpleNamespace(gr_gid=101)):
            directory = Path(root)
            states = {name: directory / name for name in ("cdr", "routing", "rtcp-window", "rtcp-capture")}
            states["cdr"].mkdir()
            states["routing"].mkdir()
            contract = {"LUMINOR_OBSERVABILITY_NODE": "fixture"}
            locks = []
            checked_units = []

            def locked_state(path, owner, *, require_drained):
                self.assertEqual(owner, 100)
                self.assertFalse(require_drained)
                locks.append(path)
                return nullcontext()

            def canonical_directory(path):
                info = path.stat()
                return SimpleNamespace(st_dev=info.st_dev, st_ino=info.st_ino, st_gid=101)

            def unit_status(unit):
                checked_units.append(unit)
                return {"LoadState": "loaded", "ActiveState": "inactive", "MainPID": "0", "ControlPID": "0"}

            tools = {
                "rotation": SimpleNamespace(identity=lambda info: (info.st_dev, info.st_ino),
                                            pinned_directory=lambda path, _: nullcontext(path)),
                "BASE": directory,
                "DEPLOY_LOCK": directory / "deploy.lock",
                "WRITER_LOCK": directory / "writer.lock",
                "STATES": states,
                "locked_file": lambda *_, **__: nullcontext(),
                "locked_state": locked_state,
                "canonical_directory": canonical_directory,
                "read_private": lambda path, *_: path.read_bytes(),
                "require_stopped": lambda: None,
                "unit_status": unit_status,
                "settings": lambda _: contract,
            }
            with CAPTURE["quiescent_observability"](tools) as (_, queues, _, _, capture_id):
                self.assertIsNone(capture_id)
                self.assertEqual(queues, {name: states[name] for name in ("cdr", "routing")})
            self.assertEqual(locks, [states["cdr"], states["routing"]])
            self.assertNotIn("luminor-sbc-rtcp-capture.service", checked_units)

            contract[CAPTURE["W2_JOURNAL_KEY"]] = "/lab/rtcp-window/events.log"
            locks.clear()
            with self.assertRaisesRegex(RuntimeError, "requires the provisioned journal and capture"):
                with CAPTURE["quiescent_observability"](tools):
                    self.fail("partial W2 profile accepted")
            self.assertEqual(locks, [])
            env = directory / "rtcp-w2.env"
            env.write_text("LUMINOR_CDR_NODE=fixture\nLUMINOR_RTCP_CAPTURE_ID=271\n"
                           "LUMINOR_RTCP_PUBLISHER_UID=100\nLUMINOR_RTCP_PUBLISHER_GID=999\n",
                           encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "does not match the installed publisher identity"):
                CAPTURE["w2_capture_id"](contract, tools)
            env.write_text(env.read_text(encoding="ascii").replace("999", "101"), encoding="ascii")
            states["rtcp-window"].mkdir()
            states["rtcp-capture"].mkdir()
            context = CAPTURE["quiescent_observability"]
            with patch.dict(context.__wrapped__.__globals__, {"W2_CAPTURE_QUEUE": states["rtcp-capture"]}):
                with CAPTURE["quiescent_observability"](tools) as (_, queues, _, _, capture_id):
                    self.assertEqual(capture_id, 271)
                    self.assertEqual(queues, states)
            self.assertEqual(locks, list(states.values()))
            self.assertIn("luminor-sbc-rtcp-capture.service", checked_units)
            self.assertIn("luminor-sbc-rtcp-admission.service", checked_units)


@unittest.skipUnless(os.geteuid() == 0, "snapshot manifests require root-owned fixtures")
class ObservabilitySnapshotManifestTest(unittest.TestCase):
    def make_snapshot(self, root, capture_id, extra_files=None):
        streams = CAPTURE["snapshot_streams"](capture_id)
        files = {"backup.dump": b"fixture"}
        for stream in streams:
            (root / "queues" / stream).mkdir(mode=0o700, parents=True)
            (root / "archive" / stream).mkdir(mode=0o700, parents=True)
            files[f"{stream}.journal"] = b"journal\n"
        (root / "queues").chmod(0o700)
        (root / "archive").chmod(0o700)
        counts = [0] * len(CAPTURE["count_tables"](capture_id))
        manifest = {"format": CAPTURE["FORMAT_VERSION"], "node": "fixture", "counts": counts}
        if capture_id is not None:
            manifest.update(format=CAPTURE["W2_FORMAT_VERSION"], capture_id=capture_id)
            (root / "queues" / "rtcp-capture").mkdir(mode=0o700)
            data = b"pending capture"
            files["queues/rtcp-capture/" + "a" * 64 + ".cdr"] = hashlib.sha256(data).digest() + data
            files["archive/rtcp-window/" + "b" * 32 + ".r1"] = b"older W2\n"
        files.update(extra_files or {})
        manifest["files"] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        for name, data in files.items():
            path = root / name
            path.write_bytes(data)
            path.chmod(0o600)
        payload = json.dumps(manifest).encode("ascii")
        (root / "manifest.json").write_bytes(payload)
        (root / "manifest.json").chmod(0o600)
        return hashlib.sha256(payload).hexdigest(), counts

    def test_restore_needs_compatible_reader_for_each_historical_source(self):
        for version, command, facts in (
            ("m3", "media-observation-format", {"ingress": {}, "egress": {"received_audio_codec": "opus/48000/2"}}),
            ("mf1", "media-offer-refusal-format", {"offer_refusal": "transcoding_quota"}),
        ):
            payload = json.dumps({"Kind": "media.finalized", "CDR": facts}).encode("ascii")
            line = f"{version}|fixture\n".encode("ascii")
            for name, data in (
                ("routing.journal", b"m1|fixture\n" + line),
                ("archive/routing/" + "b" * 32 + ".r1", line),
                ("queues/routing/" + "a" * 64 + ".cdr", hashlib.sha256(payload).digest() + payload),
            ):
                with self.subTest(name=name, version=version), TemporaryDirectory() as path:
                    root = Path(path)
                    digest, counts = self.make_snapshot(root, None, {name: data})
                    with patch("subprocess.check_output", return_value="m2\n"):
                        with self.assertRaisesRegex(RuntimeError, f"{version}-compatible spool"):
                            RESTORE["snapshot_manifest"](root, digest, "fixture")
                    with patch("subprocess.check_output", return_value=f"{version}\n") as run:
                        self.assertEqual(RESTORE["snapshot_manifest"](root, digest, "fixture"), (counts, {version}))
                        self.assertEqual(run.call_args.args[0][-1], command)

    def test_format_one_and_two_inventories(self):
        for capture_id in (None, 271):
            with self.subTest(capture_id=capture_id), TemporaryDirectory() as path:
                root = Path(path)
                digest, counts = self.make_snapshot(root, capture_id)
                self.assertEqual(RESTORE["snapshot_manifest"](root, digest, "fixture", capture_id), (counts, set()))
                if capture_id is not None:
                    with self.assertRaisesRegex(RuntimeError, "capture ID differs"):
                        RESTORE["snapshot_manifest"](root, digest, "fixture", capture_id + 1)
                    with self.assertRaises(RuntimeError):
                        RESTORE["snapshot_manifest"](root, digest, "fixture")
                    queued = root / "queues" / "rtcp-capture" / ("a" * 64 + ".cdr")
                    queued.write_bytes(b"corrupt")
                    with self.assertRaisesRegex(RuntimeError, "corrupt spool entry"):
                        RESTORE["snapshot_manifest"](root, digest, "fixture", capture_id)


if __name__ == "__main__":
    unittest.main()
