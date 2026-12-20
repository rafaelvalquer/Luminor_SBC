"""Check forwarding decisions that require kernel support unavailable in some labs."""

import hashlib
import importlib.util
from configparser import ConfigParser
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rtpengine_ng import summarize_session


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rtpengine_runtime", ROOT / "installer/rtpengine-runtime.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class MediaForwardingTest(unittest.TestCase):
    def test_luminor_daemon_requires_its_manifest_and_matching_hash(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            daemon = root / "rtpengine"
            manifest = root / "SHA256SUMS"
            with patch.object(runtime, "LUMINOR_RTPENGINE", daemon), \
                    patch.object(runtime, "LUMINOR_RTPENGINE_MANIFEST", manifest):
                self.assertEqual(runtime.media_binary(), runtime.RTPENGINE)
                daemon.write_bytes(b"candidate daemon")
                daemon.chmod(0o755)
                with self.assertRaises(FileNotFoundError):
                    runtime.media_binary()
                digest = hashlib.sha256(daemon.read_bytes()).hexdigest()
                manifest.write_text(f"{digest}  rtpengine\n", encoding="ascii")
                self.assertEqual(runtime.media_binary(), str(daemon))
                daemon.write_bytes(b"damaged package")
                with self.assertRaisesRegex(ValueError, "checksum did not match"):
                    runtime.media_binary()

    def test_occupied_table_falls_back_or_fails(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            control = root / "control"
            control.touch()
            (root / "42").mkdir()
            config = root / "rtpengine.conf"
            config.write_text("[rtpengine]\n", encoding="utf-8")
            with patch.object(runtime, "KERNEL_CONTROL", control), \
                    patch.object(runtime.subprocess, "run") as status, \
                    patch.dict(runtime.os.environ, {"LUMINOR_MEDIA_KERNEL_TABLE": "42"}, clear=True):
                status.return_value.returncode = 0
                command, reason = runtime.command(config, "AUTO")
                self.assertIn("--table=-1", command)
                self.assertIn("already in use", reason)
                with self.assertRaisesRegex(ValueError, "already in use"):
                    runtime.command(config, "KERNEL")
                (root / "42").rmdir()
                command, _ = runtime.command(config, "KERNEL")
                self.assertIn("--table=42", command)
                self.assertIn("--no-fallback", command)
                self.assertIn("--nftables-chain=", command)

    def test_w2_uses_only_private_unix_ingress(self):
        with TemporaryDirectory() as directory:
            config = Path(directory) / "rtpengine.conf"
            config.write_text("[rtpengine]\n", encoding="utf-8")
            with patch.object(runtime, "media_binary", return_value=str(runtime.LUMINOR_RTPENGINE)), \
                    patch.dict(runtime.os.environ, {}, clear=True):
                command, _ = runtime.command(config, "USERSPACE")
                self.assertFalse(any(arg.startswith("--homer") for arg in command))

                runtime.os.environ["LUMINOR_RTCP_CAPTURE_ID"] = "2147483647"
                command, _ = runtime.command(config, "USERSPACE")
                self.assertEqual([arg for arg in command if arg.startswith("--homer")], [
                    "--homer-unix=/run/luminor-rtcp-ingress/hep.sock",
                    "--homer-id=2147483647", "--homer-enable-rtcp-monologues",
                ])
                self.assertIn("--table=-1", command)

                for invalid in ("", "0", "01", "-1", "2147483648", "３"):
                    with self.subTest(capture_id=invalid):
                        runtime.os.environ["LUMINOR_RTCP_CAPTURE_ID"] = invalid
                        with self.assertRaisesRegex(ValueError, "positive signed"):
                            runtime.command(config, "USERSPACE")

                runtime.os.environ["LUMINOR_RTCP_CAPTURE_ID"] = "1"
                config.write_text("[rtpengine]\nhomer = 127.0.0.1:9060\n", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "owns all Homer options"):
                    runtime.command(config, "USERSPACE")

                with patch.object(runtime, "media_binary", return_value=runtime.RTPENGINE):
                    with self.assertRaisesRegex(ValueError, "packaged Luminor"):
                        runtime.command(config, "USERSPACE")

    def test_deferred_w2_requires_explicit_direction_admission(self):
        base = {"listen-ng": "127.0.0.1:2223"}
        for valid in ("0,0,0,0", "2,2,1,1", "-1,0,18446744073709551615,1", "00000000000000000000001,2,1,1"):
            runtime.validate_deferred_media({**base, "codec-direction-limits": valid})
        for invalid in ("", "1,2,3", "1,2,-2,0", "1,2,3,18446744073709551616", "1,2,3, 4"):
            with self.subTest(limits=invalid), self.assertRaisesRegex(ValueError, "four explicit"):
                runtime.validate_deferred_media({**base, "codec-direction-limits": invalid})
        for key in ("listen-ng", "listen-ng-tcp", "listen-cli", "redis"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "exclusive local NG"):
                runtime.validate_deferred_media({**base, "codec-direction-limits": "0,0,0,0", key: "192.0.2.1:2223"})

    def test_media_policy_rejects_incompatible_settings_before_launch(self):
        for key, value in (("nftables-start", "yes"), ("iptables-chain", "INPUT"),
                           ("no-fallback", "true"), ("max-codec-transcoding-sessions", "2147483648")):
            settings = ConfigParser()
            settings["rtpengine"] = {key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                runtime.validate_media_policy(settings["rtpengine"])

    def test_kernel_flag_requires_packet_evidence(self):
        stream = {"flags": ["RTP", "kernelized"], "stats": {"packets": 100}}
        response = {"tags": {"example": {"medias": [{"streams": [stream]}]}}}
        for kernel, user, expected in ((None, None, None), (0, 9, "USERSPACE"),
                                       (9, 9, "MIXED"), (10, 9, "KERNEL")):
            with self.subTest(last_kernel=kernel, last_user=user):
                stream.update({"last kernel packet": kernel, "last user packet": user})
                result, = summarize_session(response, "example")["streams"]
                self.assertEqual(result["forwarding"], expected)


if __name__ == "__main__":
    unittest.main()
