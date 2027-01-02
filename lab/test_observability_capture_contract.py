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
from unittest.mock import Mock, patch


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
            self.assertNotIn(CAPTURE["STANDARD_UNIT"], checked_units)

            contract[CAPTURE["W2_DEFERRED_KEY"]] = "1"
            with env.open("a", encoding="ascii") as publisher:
                publisher.write(f"{CAPTURE['W2_DEFERRED_KEY']}=1\n")
            media_pair = "a" * 64
            with patch.dict(context.__wrapped__.__globals__, {
                "W2_CAPTURE_QUEUE": states["rtcp-capture"],
                "selected_media_pair": lambda: media_pair,
            }):
                with context(tools, media_pair):
                    self.assertIn(CAPTURE["STANDARD_UNIT"], checked_units)
                tools["unit_status"] = lambda unit: {} if unit == CAPTURE["STANDARD_UNIT"] else unit_status(unit)
                with self.assertRaisesRegex(RuntimeError, "stop luminor-sbc-media-standard.service"):
                    with context(tools, media_pair):
                        self.fail("active Standard relay was accepted")

    def test_dual_recovery_validates_only_the_side_selected_by_the_database(self):
        recover = RESTORE["check_signaling_recovery"]
        pair = "a" * 64
        root = CAPTURE["ALPHA_CONFIG"]
        signaling, primary, standard = root / "opensips.cfg", root / "rtpengine.conf", CAPTURE["STANDARD_CONFIG"]
        paths = {}
        selected = {}
        entries = []
        for index, final in enumerate((signaling, primary, standard)):
            reserve = root / f".fixture-{index}"
            old, new = f"old-{index}", f"new-{index}"
            entries.append({"final": str(final), "reserve": str(reserve), "original": old, "new": new})
            published = (final, reserve) if index != 1 else (reserve, final)
            paths[published[0]], paths[published[1]] = new, old
            selected[final] = published
        check_pair = Mock()
        check_signaling = Mock()
        globals_ = recover.__globals__
        with patch.dict(globals_["CAPTURE"], {"check_media_pair": check_pair}), \
                patch.dict(globals_["RECOVERY"], {"paths": lambda entry: (Path(entry["final"]), Path(entry["reserve"])),
                                                  "fingerprint": paths.get}), \
                patch.dict(globals_, {"check_staged_signaling": check_signaling, "check_restore_artifact": Mock()}):
            for committed, index in ((True, 0), (False, 1)):
                recover({"files": entries}, True, committed, {}, 271, pair)
                check_pair.assert_called_with(selected[primary][index], selected[standard][index],
                                              selected[signaling][index])
                check_signaling.assert_called_with(selected[signaling][index], True, {}, 271, pair)
            with self.assertRaisesRegex(RuntimeError, "lacks coordinated configuration files"):
                recover({"files": entries[:-1]}, True, True, {}, 271, pair)

    def test_pair_validator_reads_the_pinned_snapshot_in_its_child(self):
        check = CAPTURE["check_media_pair"]
        with TemporaryDirectory() as directory, patch.dict(check.__globals__, {
            "RTPENGINE_RUNTIME": LAB.parent / "installer" / "rtpengine-runtime.py",
        }):
            root = Path(directory)
            base = "[rtpengine]\ninterface=192.0.2.20\n"
            (root / "primary").write_text(base + "listen-ng=127.0.0.1:2223\nport-min=20000\n"
                                          "port-max=20199\ncodec-direction-limits=1,1,1,1\n", encoding="ascii")
            (root / "standard").write_text(base + "listen-ng=127.0.0.1:2224\nport-min=20200\n"
                                           "port-max=20399\n", encoding="ascii")
            (root / "signaling").write_text("socket=udp:192.0.2.20:5060\n", encoding="ascii")
            with MAINTENANCE["rotation"].pinned_directory(root, MAINTENANCE["rotation"].identity(root.stat())) as pinned:
                inventory = check(pinned / "primary", pinned / "standard", pinned / "signaling")
                self.assertEqual(inventory, {"media_bind": "192.0.2.20", "w2_rtp": "20000-20199",
                                             "standard_rtp": "20200-20399", "sip_listeners": ["udp:192.0.2.20:5060"]})
                with self.assertRaisesRegex(RuntimeError, "invalid Standard/W2 signaling or relay configuration"):
                    check(pinned / "primary", pinned / "primary", pinned / "signaling")

    def test_restore_requires_the_provisioned_bind_ranges_and_sip_sockets(self):
        check = CAPTURE["check_media_pair"]
        compare = RESTORE["require_matching_media_resources"]
        with TemporaryDirectory() as directory, patch.dict(check.__globals__, {
            "RTPENGINE_RUNTIME": LAB.parent / "installer" / "rtpengine-runtime.py",
        }), patch.dict(compare.__globals__["CAPTURE"], {"check_media_pair": check}):
            root = Path(directory)
            active = tuple(root / f"active-{name}" for name in ("primary", "standard", "signaling"))
            staged = tuple(root / f"staged-{name}" for name in ("primary", "standard", "signaling"))
            base = "[rtpengine]\ninterface=192.0.2.20\n"
            primary = base + "listen-ng=127.0.0.1:2223\nport-min=20000\nport-max=20199\ncodec-direction-limits=1,1,1,1\n"
            standard = base + "listen-ng=127.0.0.1:2224\nport-min=20200\nport-max=20399\n"
            listeners = ("socket=udp:192.0.2.20:5060\n", "socket=tls:192.0.2.21:5061\n")
            for file, content in zip(active, (primary, standard, "".join(listeners)), strict=True):
                file.write_text(content, encoding="ascii")
            named = "interface=inside/192.0.2.20;outside/192.0.2.21!198.51.100.20"
            pair = tuple(item.replace("interface=192.0.2.20", named) for item in (primary, standard))
            for file, content in zip(staged, (*pair, "".join(listeners)), strict=True):
                file.write_text(content, encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "resources differ from the provisioned destination"):
                compare(active, staged)
            for file, content in zip(active, (*pair, "".join(listeners)), strict=True):
                file.write_text(content, encoding="ascii")
            compare(active, staged)
            for file, content in zip(staged[:2], pair, strict=True):
                file.write_text(content.replace("198.51.100.20", "198.51.100.21"), encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "resources differ from the provisioned destination"):
                compare(active, staged)
            for file, content in zip(active[:2], (primary, standard), strict=True):
                file.write_text(content, encoding="ascii")
            for changed in (
                    (primary, standard, "".join(reversed(listeners))),
                    (primary.replace("interface=192.0.2.20", "interface=192.0.2.22"),
                     standard.replace("interface=192.0.2.20", "interface=192.0.2.22"), "".join(listeners)),
                    (primary, standard.replace("20399", "20499"), "".join(listeners)),
                    (primary, standard, "".join(listeners).replace("5061", "5063"))):
                with self.subTest(configuration=changed):
                    for file, content in zip(staged, changed, strict=True):
                        file.write_text(content, encoding="ascii")
                    if changed == (primary, standard, "".join(reversed(listeners))):
                        compare(active, staged)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "resources differ from the provisioned destination"):
                            compare(active, staged)


@unittest.skipUnless(os.geteuid() == 0, "snapshot manifests require root-owned fixtures")
class ObservabilitySnapshotManifestTest(unittest.TestCase):
    def make_snapshot(self, root, capture_id, extra_files=None, media_pair=None):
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
        if media_pair is not None:
            manifest.update(format=CAPTURE["DUAL_FORMAT_VERSION"], media_pair_sha256=media_pair)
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

    def test_dual_snapshot_requires_compatible_pair_and_both_relay_files(self):
        pair = "a" * 64
        commit = "b" * 40
        standard = CAPTURE["STANDARD_CONFIG"].name
        snapshot_manifest = RESTORE["snapshot_manifest"]
        with TemporaryDirectory() as path:
            root = Path(path)
            (root / "alpha").mkdir(mode=0o700)
            files = {f"alpha/{name}": b"fixture\n" for name in CAPTURE["alpha_files"](pair)}
            files["alpha/COMMIT"] = commit.encode("ascii")
            digest, counts = self.make_snapshot(root, 271, files, media_pair=pair)
            with patch.dict(snapshot_manifest.__globals__["CAPTURE"], {"alpha_commit": lambda: root / commit / "COMMIT"}):
                self.assertEqual(snapshot_manifest(root, digest, "fixture", 271, media_pair=pair), (counts, set()))
            with self.assertRaisesRegex(RuntimeError, "format or node mismatch"):
                snapshot_manifest(root, digest, "fixture", 271)
            with self.assertRaisesRegex(RuntimeError, "media pairs differ"):
                snapshot_manifest(root, digest, "fixture", 271, media_pair="c" * 64)
            (root / "alpha" / standard).write_text("changed", encoding="ascii")
            with self.assertRaisesRegex(RuntimeError, "snapshot checksum mismatch"):
                snapshot_manifest(root, digest, "fixture", 271, media_pair=pair)

    def test_dual_staging_rejects_a_valid_configuration_replaced_after_authentication(self):
        pair = "a" * 64
        commit = "b" * 40
        verify = RESTORE["verified_snapshot_manifest"]
        stage = RESTORE["stage_file"]
        check = CAPTURE["check_media_pair"]
        standard = CAPTURE["STANDARD_CONFIG"].name
        base = b"[rtpengine]\ninterface=192.0.2.20\n"
        original = base + b"listen-ng=127.0.0.1:2224\nport-min=20200\nport-max=20399\n"
        with TemporaryDirectory() as path:
            root = Path(path)
            alpha = root / "alpha"
            alpha.mkdir(mode=0o700)
            files = {f"alpha/{name}": b"fixture\n" for name in CAPTURE["alpha_files"](pair)}
            files.update({
                "alpha/COMMIT": commit.encode("ascii"),
                "alpha/opensips.cfg": b"socket=udp:192.0.2.20:5060\n",
                "alpha/rtpengine.conf": base + b"listen-ng=127.0.0.1:2223\nport-min=20000\nport-max=20199\n"
                                             b"codec-direction-limits=1,1,1,1\n",
                f"alpha/{standard}": original,
            })
            digest, _ = self.make_snapshot(root, 271, files, media_pair=pair)
            with patch.dict(verify.__globals__["CAPTURE"], {"alpha_commit": lambda: root / commit / "COMMIT"}):
                _, _, cfg_digests = verify(root, digest, "fixture", 271, media_pair=pair)
            source = alpha / standard
            device = root.stat().st_dev
            staged = root / "original-copy"
            stage(source, staged, (0, 0, 0o644), expected_sha256=cfg_digests[standard], source_device=device)
            self.assertEqual(staged.read_bytes(), original)

            replacement = alpha / "new-standard.conf"
            replacement.write_bytes(original + b"delete-delay=1\n")
            replacement.chmod(0o600)
            replacement.replace(source)
            with patch.dict(check.__globals__, {"RTPENGINE_RUNTIME": LAB.parent / "installer" / "rtpengine-runtime.py"}):
                check(alpha / "rtpengine.conf", source, alpha / "opensips.cfg")
            with self.assertRaisesRegex(RuntimeError, "snapshot configuration changed during staging"):
                stage(source, root / "changed-copy", (0, 0, 0o644), expected_sha256=cfg_digests[standard],
                      source_device=device)
            source.unlink()
            source.symlink_to(staged)
            with self.assertRaises(OSError):
                stage(source, root / "symlink-copy", (0, 0, 0o644), expected_sha256=cfg_digests[standard],
                      source_device=device)


if __name__ == "__main__":
    unittest.main()
