import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from rc2_runner import BINARIES, NATIVE_CPUS, RYZEN_CPUS, RYZEN_SIPP_SHA256, check_network, mapped_hash_overlay, render_rtp_uas, ryzen_profile, setup, sipp


class RyzenRunnerTest(TestCase):
    def test_overlay_compares_backing_device_in_both_mapping_views(self):
        with TemporaryDirectory() as directory:
            library = Path(directory) / "libbcg729.so.0"
            library.write_bytes(b"verified")
            mapping = f"00400000-00401000 r--p 00000000 08:40 1467534 {library.resolve()}\n"
            with patch("rc2_runner.mmap.mmap"), patch("rc2_runner.Path.read_text", side_effect=[mapping, mapping]):
                self.assertEqual(len(mapped_hash_overlay(100, library)), 64)
            changed = mapping.replace("08:40", "08:41")
            with patch("rc2_runner.mmap.mmap"), patch("rc2_runner.Path.read_text", side_effect=[mapping, changed]):
                with self.assertRaisesRegex(RuntimeError, "exclusivamente"):
                    mapped_hash_overlay(100, library)

    def test_rtp_uas_accepts_duplicate_ack_without_advancing(self):
        original = '<nop/>\n  <recv request="BYE" timeout="20000"/>\n'
        rendered = render_rtp_uas(original)
        self.assertEqual(rendered, '<nop/>\n  <recv request="ACK" optional="true" advance_state="false"/>\n'
                                  '  <recv request="BYE" timeout="20000"/>\n')
        with self.assertRaisesRegex(ValueError, "única"):
            render_rtp_uas(original * 2)

    def test_native_and_ryzen_sipp_affinities(self):
        native = sipp(Path("uac.xml"), "192.168.56.10", 21000, 10)
        ryzen = sipp(Path("uac.xml"), "192.168.56.10", 21000, 10, RYZEN_CPUS[1])
        self.assertEqual(NATIVE_CPUS, ((0, 1), (2, 3)))
        self.assertEqual(native[:3], ["taskset", "-c", "2,3"])
        self.assertEqual(ryzen[:3], ["taskset", "-c", "20,22"])
        self.assertEqual(native[3:], ryzen[3:])
        self.assertEqual(RYZEN_CPUS[0], (16, 18))

    def test_native_network_rejects_pid_one_namespace(self):
        with patch("rc2_runner.os.readlink", return_value="net:[1]"), patch(
            "rc2_runner.subprocess.check_output"
        ) as ip:
            with self.assertRaisesRegex(ValueError, "namespace descartável"):
                check_network(False)
            ip.assert_not_called()
        with patch("rc2_runner.os.readlink", side_effect=["net:[2]", "net:[1]"]), patch(
            "rc2_runner.subprocess.check_output", return_value=b'[{"ifname":"lo"}]'
        ) as ip:
            self.assertEqual(check_network(False), "net:[2]")
            ip.assert_called_once_with(["ip", "-j", "link"])

    def test_docker_network_requires_its_pid_one_and_no_routes_or_other_links(self):
        for replies, reason in (
            ((b"", b"", b'[{"ifname":"lo"}]'), None),
            ((b"default via 192.0.2.1",), "rota padrão"),
            ((b"", b"default via fe80::1"), "rota padrão"),
            ((b"", b"", b'[{"ifname":"lo"},{"ifname":"eth0"}]'), "apenas loopback"),
        ):
            with self.subTest(reason=reason), patch("rc2_runner.os.readlink", return_value="net:[3]"), patch(
                "rc2_runner.Path.is_file", return_value=True
            ), patch("rc2_runner.subprocess.check_output", side_effect=replies):
                if reason:
                    with self.assertRaisesRegex(ValueError, reason):
                        check_network(True)
                else:
                    self.assertEqual(check_network(True), "net:[3]")
        for namespaces, marker in ((["net:[2]", "net:[1]"], True), (["net:[1]", "net:[1]"], False)):
            with self.subTest(marker=marker, namespaces=namespaces), patch("rc2_runner.os.readlink",
                                                                         side_effect=namespaces), patch(
                "rc2_runner.Path.is_file", return_value=marker
            ):
                with self.assertRaisesRegex(ValueError, "próprio contêiner"):
                    check_network(True)

    def test_archived_runtime_still_requires_the_original_index_and_pinned_hashes(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            archive = base / "runtime"
            archive.mkdir()
            index = base / "runtime-index.json"
            hashes = {name: "a" * 64 for name in BINARIES}
            index.write_text(json.dumps({
                "diretorio": "/var/tmp/luminor-candidate-9ce3c17.Test/runtime.Bin",
                "sha256": hashes,
            }), encoding="utf-8")
            with patch("rc2_runner.check_network"), patch("rc2_runner.RYZEN_RUNTIME", archive), patch(
                "rc2_runner.digest", return_value="b" * 64
            ), patch("rc2_runner.subprocess.run") as ip:
                with self.assertRaisesRegex(ValueError, "Hashes do runtime"):
                    setup(index, base, docker_ryzen=True)
                ip.assert_not_called()
            index.write_text(json.dumps({"diretorio": "/tmp/untrusted/runtime.Bin", "sha256": hashes}), encoding="utf-8")
            with patch("rc2_runner.check_network"), patch("rc2_runner.RYZEN_RUNTIME", archive), patch(
                "rc2_runner.subprocess.run", side_effect=subprocess.SubprocessError
            ) as ip:
                with self.assertRaisesRegex(ValueError, "Runtime pareado fora"):
                    setup(index, base, docker_ryzen=True)
                ip.assert_not_called()

    def test_ryzen_refuses_cpu_or_smt_overlap_and_unpinned_sipp(self):
        lock = SimpleNamespace(st_dev=100, st_ino=200)
        fcntl = SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=Mock())
        cpus = {16, 18, 20, 22}
        distinct = ["16-17", "18-19", "20-21", "22-23"]
        for affinity, siblings, sha, reason in (
            (cpus, distinct, RYZEN_SIPP_SHA256, None),
            ({16, 18, 20}, distinct, RYZEN_SIPP_SHA256, "cpuset"),
            (cpus, ["16-17", "16-17", "20-21", "22-23"], RYZEN_SIPP_SHA256, "irmãos SMT"),
            (cpus, distinct, "0" * 64, "binário pinado"),
        ):
            with self.subTest(reason=reason), patch.dict("sys.modules", {"fcntl": fcntl}), patch(
                "rc2_runner.Path.stat", return_value=lock
            ), patch("rc2_runner.os.fstat", return_value=lock), patch("rc2_runner.os.sched_getaffinity",
                                                                    return_value=affinity, create=True), patch(
                "rc2_runner.Path.read_text", side_effect=siblings
            ), patch("rc2_runner.shutil.which", return_value="/usr/bin/sipp"), patch(
                "rc2_runner.digest", return_value=sha
            ):
                if reason:
                    with self.assertRaisesRegex(ValueError, reason):
                        ryzen_profile()
                else:
                    self.assertEqual(ryzen_profile()["sipp_sha256"], RYZEN_SIPP_SHA256)
                    fcntl.flock.assert_called_with(9, 6)
