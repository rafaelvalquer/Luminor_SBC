"""Qualifica sem tráfego o layout selado da sonda UDP P4."""

import os
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

if not hasattr(os, "memfd_create"):
    raise unittest.SkipTest("requer memfd no Linux")

import fcntl

from audit_bridge_udp_stage import BUFFER_HEADER
from bridge_udp_probe import NG_PORT, RECORDS, MAX_RECORDS, UdpProbe


@unittest.skipUnless(shutil.which("cc"), "requer cc")
class UdpStageBufferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # O objeto compartilhado precisa de um filesystem que permita executá-lo.
        directory = TemporaryDirectory(dir="/tmp")
        cls.addClassCleanup(directory.cleanup)
        cls.library = Path(directory.name) / "bridge-udp-stage.so"
        cls.executable = Path("/usr/bin/true").resolve(strict=True)
        source = Path(__file__).with_name("bridge_udp_stage.c")
        subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared",
                        "-fPIC", str(source), "-o", str(cls.library), "-ldl"], check=True)

    def probe(self, capacity):
        daemon = SimpleNamespace(ng_port=NG_PORT, port_min=32000, port_max=32099)
        probe = UdpProbe(self.library, self.executable, daemon, {}, capacity=capacity)
        return probe

    def test_constructor_preserves_control_trailer_and_declares_sealed_capacity(self):
        for capacity in (RECORDS, MAX_RECORDS):
            with self.subTest(capacity=capacity):
                probe = self.probe(capacity)
                try:
                    probe.arm(1)
                    control = os.pread(probe.fd, 16, probe.buffer_bytes)
                    child = subprocess.run([probe.executable], env=probe.child_env(),
                                           pass_fds=(probe.fd,), capture_output=True)
                    self.assertEqual(child.returncode, 0, child.stderr)
                    header = BUFFER_HEADER.unpack(os.pread(probe.fd, BUFFER_HEADER.size, 0))
                    self.assertEqual(header, (b"LURTPB1\0", 1, 216, capacity, 0, 0, 0))
                    self.assertEqual(os.pread(probe.fd, 16, probe.buffer_bytes), control)
                    self.assertEqual(struct.unpack("<QQ", control),
                                     (probe.evidence["arm_start_monotonic_ns"],
                                      probe.evidence["arm_end_monotonic_ns"]))
                finally:
                    os.close(probe.fd)

    def test_constructor_rejects_unsealed_and_invalid_lengths(self):
        for capacity, sealed, extra in ((RECORDS, False, 0), (RECORDS - 1, True, 0),
                                        (MAX_RECORDS + 1, True, 0), (RECORDS, True, 1)):
            with self.subTest(capacity=capacity, sealed=sealed, extra=extra):
                fd = os.memfd_create("invalid-udp-buffer", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                try:
                    os.ftruncate(fd, BUFFER_HEADER.size + 216 * capacity + 16 + extra)
                    if sealed:
                        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
                    child = subprocess.run([self.executable], pass_fds=(fd,), capture_output=True,
                                           env={"LD_PRELOAD": str(self.library),
                                                "LUMINOR_UDP_STAGE_EXE": str(self.executable),
                                                "LUMINOR_UDP_STAGE_MEMFD": str(fd),
                                                "LUMINOR_UDP_STAGE_TRACK_PORTS": "1",
                                                "LUMINOR_UDP_STAGE_P4_PORTS": "32000:32099"})
                    self.assertEqual(child.returncode, 126, child.stderr)
                    self.assertIn(b"buffer sem tamanho fixo", child.stderr)
                finally:
                    os.close(fd)

    def test_constructor_requires_p4_for_g729_and_rejects_unknown_codec(self):
        fd = os.memfd_create("udp-stage-codec", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        self.addCleanup(os.close, fd)
        os.ftruncate(fd, BUFFER_HEADER.size + 216 * RECORDS + 16)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK)
        env = {"LD_PRELOAD": str(self.library),
               "LUMINOR_UDP_STAGE_EXE": str(self.executable),
               "LUMINOR_UDP_STAGE_MEMFD": str(fd),
               "LUMINOR_UDP_STAGE_TRACK_PORTS": "1"}
        for codec, p4, message in (("G729", False, b"coleta G729 exige buffer P4"),
                                   ("PCMU", True, b"codec de coleta"),
                                   ("G729", True, None)):
            with self.subTest(codec=codec, p4=p4):
                child_env = dict(env, LUMINOR_UDP_STAGE_CODEC=codec)
                if p4:
                    child_env["LUMINOR_UDP_STAGE_P4_PORTS"] = "32000:32099"
                child = subprocess.run([self.executable], env=child_env, pass_fds=(fd,),
                                       capture_output=True)
                if message:
                    self.assertEqual(child.returncode, 126, child.stderr)
                    self.assertIn(message, child.stderr)
                else:
                    self.assertEqual(child.returncode, 0, child.stderr)
                    header = BUFFER_HEADER.unpack(os.pread(fd, BUFFER_HEADER.size, 0))
                    self.assertEqual(header, (b"LURTPB1\0", 1, 216, RECORDS, 0, 0, 0))

    def test_export_rejects_unconfirmed_writer(self):
        probe = self.probe(RECORDS)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaisesRegex(ValueError, "escritor"):
                probe.finish(path, writer_stopped=False)
            self.assertEqual(list(path.iterdir()), [])
            with self.assertRaises(OSError):
                os.fstat(probe.fd)
