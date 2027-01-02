"""Check forwarding decisions that require kernel support unavailable in some labs."""

import hashlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
from configparser import ConfigParser
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from rtpengine_ng import ng_socket_inode, ping_owned, summarize_session


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rtpengine_runtime", ROOT / "installer/rtpengine-runtime.py")
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


class MediaForwardingTest(unittest.TestCase):
    def test_g729_audio_windows_keep_decoder_history(self):
        decode = run_path(str(ROOT / "lab/check-transcode-profile-sip.py"))["decode_g729_window"]
        first_payload, second_payload = b"a" * 10, b"b" * 10
        first_pcm, second_pcm = b"\1\0" * 80, b"\2\0" * 80
        history = bytearray()
        with TemporaryDirectory() as directory, patch.object(subprocess, "run") as ffmpeg:
            first = Path(directory) / "first.wav"
            second = Path(directory) / "second.wav"
            ffmpeg.return_value.stdout = first_pcm
            decode(first, first_payload, history)
            ffmpeg.return_value.stdout = first_pcm + second_pcm
            decode(second, second_payload, history)
            self.assertEqual(ffmpeg.call_args.kwargs["input"], first_payload + second_payload)
            self.assertEqual(history, first_payload + second_payload)
            with wave.open(str(second), "rb") as output:
                self.assertEqual(output.getnframes(), 80)
                self.assertEqual(output.readframes(80), second_pcm)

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

    def test_standard_pair_preflight_uses_the_configured_resource_ranges(self):
        with TemporaryDirectory() as directory:
            primary = Path(directory) / "rtpengine.conf"
            standard = Path(directory) / "rtpengine-standard.conf"
            interface = "interface=192.0.2.20!198.51.100.20\n"
            base = "[rtpengine]\n" + interface
            primary.write_text(base + "listen-ng=127.0.0.1:2223\nport-min=20000\nport-max=20199\n"
                               "codec-direction-limits=1,1,1,1\n", encoding="utf-8")
            secondary = base + "listen-ng=127.0.0.1:2224\nport-min=20400\nport-max=20599\n"
            standard.write_text(secondary, encoding="utf-8")
            with patch.dict(runtime.os.environ, {}, clear=True), \
                    patch.object(runtime, "verify_deferred_pair") as verify, \
                    patch.object(runtime, "media_binary", return_value=str(runtime.LUMINOR_RTPENGINE)):
                with self.assertRaisesRegex(ValueError, "requires a paired W2 release"):
                    runtime.standard_command(standard, primary, "USERSPACE")
                with patch.object(runtime, "DEFERRED_PAIR_RELEASE", True):
                    launch, decision = runtime.standard_command(standard, primary, "USERSPACE")
                    self.assertEqual(launch, [str(runtime.LUMINOR_RTPENGINE), "--config-file=none",
                                             "--foreground", "--log-stderr", "--nftables-chain=", "--table=-1",
                                             "--interface=192.0.2.20!198.51.100.20", "--listen-ng=127.0.0.1:2224",
                                             "--port-min=20400", "--port-max=20599"])
                    self.assertEqual(decision, "Standard relay in userspace")
                    with patch.dict(runtime.os.environ, {"LUMINOR_RTCP_CAPTURE_ID": "271"}):
                        with self.assertRaisesRegex(ValueError, "cannot use the W2 capture environment"):
                            runtime.standard_command(standard, primary, "USERSPACE")
                    standard.write_text(secondary + "delete-delay=008\n", encoding="utf-8")
                    launch, _ = runtime.standard_command(standard, primary, "USERSPACE")
                    self.assertEqual(launch[-1], "--delete-delay=8")
                self.assertEqual(verify.call_count, 2)
            args = [sys.executable, "-B", str(ROOT / "installer/rtpengine-runtime.py"),
                    "--check-standard-pair", str(standard), str(primary)]
            result = subprocess.run(args, check=True, text=True, capture_output=True)
            self.assertEqual(json.loads(result.stdout), {
                "media_bind": "192.0.2.20", "w2_rtp": "20000-20199", "standard_rtp": "20400-20599",
            })
            signaling = Path(directory) / "opensips.cfg"
            signaling.write_text("socket=hep_udp:127.0.0.1:9061\nsocket=udp:127.0.0.1:15060\n"
                                 "socket=udp:192.0.2.20:5060 as 198.51.100.20:5060\n"
                                 "socket=tls:192.0.2.20:20400\n"
                                 "socket=udp:192.0.2.21:20000\n", encoding="utf-8")
            result = subprocess.run(args + ["--signaling-config", str(signaling)], check=True,
                                    text=True, capture_output=True)
            self.assertEqual(json.loads(result.stdout)["sip_listeners"],
                             ["udp:192.0.2.20:5060", "tls:192.0.2.20:20400", "udp:192.0.2.21:20000"])
            for socket_line, error in (
                ("socket=udp:192.0.2.20:20000", "overlaps an RTP range"),
                ("socket=udp:192.0.2.20:20599", "overlaps an RTP range"),
                ("socket=udp:192.0.2.21:2224", "uses an NG control port"),
                ("socket=udp:0.0.0.0:5060", "specific IPv4 bind"),
                ("socket=udp:[::]:5060", "compiled IPv4 SIP socket"),
                ("socket=udp:192.0.2.20:5060 as 127.0.0.1:5060", "invalid advertised"),
                ("socket=udp:192.0.2.20:5060 as 198.51.100.20:999", "invalid advertised"),
                ('include_file "other.cfg"\nsocket=udp:192.0.2.20:5060', "self-contained"),
                ("socket=udp:127.0.0.1:15060", "non-loopback SIP socket"),
            ):
                with self.subTest(socket=socket_line):
                    signaling.write_text(socket_line + "\n", encoding="utf-8")
                    invalid = subprocess.run(args + ["--signaling-config", str(signaling)],
                                             text=True, capture_output=True)
                    self.assertNotEqual(invalid.returncode, 0)
                    self.assertEqual(invalid.stdout, "")
                    self.assertIn(error, invalid.stderr)
            for content, error in (
                (secondary.replace("20400", "20199"), "ranges overlap"),
                (secondary.replace("20400", "2224"), "avoid the NG"),
                (secondary.replace("20599", "65536"), "avoid the NG"),
                (secondary.replace("20599", "20402"), "two complete RTP/RTCP"),
                (secondary.replace("20400", "20401").replace("20599", "20404"), "two complete RTP/RTCP"),
                (secondary.replace("port-min=20400\n", ""), "explicit decimal"),
                (secondary.replace("127.0.0.1", "0.0.0.0"), "requires local NG"),
                (secondary.replace("192.0.2.20", "192.0.2.21"), "common media interface"),
                (secondary + "listen-http=127.0.0.1:8080\n", "unsupported directive"),
                (secondary + "codec-direction-limits=-1,-1,-1,-1\n", "unsupported directive"),
                (secondary + "table=42\n", "requires USERSPACE"),
            ):
                with self.subTest(error=error):
                    standard.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, error):
                        runtime.media_pair(runtime.read_pair_config(primary), runtime.read_pair_config(standard))

    def test_named_pair_validates_all_binds_and_preserves_default_order(self):
        interfaces = "inside/192.0.2.20;outside/192.0.2.21!198.51.100.20"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            w2, standard, sip = (root / name for name in ("w2.conf", "standard.conf", "opensips.cfg"))
            base = f"[rtpengine]\ninterface={interfaces}\n"
            primary = base + "listen-ng=127.0.0.1:2223\nport-min=20000\nport-max=20199\ncodec-direction-limits=1,1,1,1\n"
            secondary = base + "listen-ng=127.0.0.1:2224\nport-min=20200\nport-max=20399\n"
            w2.write_text(primary, encoding="ascii")
            standard.write_text(secondary, encoding="ascii")
            sip.write_text("socket=udp:192.0.2.20:5060\n", encoding="ascii")
            pair = runtime.read_pair_config(w2), runtime.read_pair_config(standard)
            with patch.dict(runtime.os.environ, {}, clear=True), \
                    patch.object(runtime, "verify_deferred_pair"), \
                    patch.object(runtime, "DEFERRED_PAIR_RELEASE", True), \
                    patch.object(runtime, "media_binary", return_value=str(runtime.LUMINOR_RTPENGINE)):
                launch, _ = runtime.standard_command(standard, w2, "USERSPACE")
            self.assertEqual([arg for arg in launch if arg.startswith("--interface=")],
                             ["--interface=inside/192.0.2.20", "--interface=outside/192.0.2.21!198.51.100.20"])
            inventory = runtime.media_pair(*pair, sip)
            self.assertEqual(inventory["media_bind"], "192.0.2.20")
            self.assertEqual(inventory["media_interfaces"], [
                {"name": "inside", "bind": "192.0.2.20", "advertised_ip": None},
                {"name": "outside", "bind": "192.0.2.21", "advertised_ip": "198.51.100.20"},
            ])
            sip.write_text("socket=udp:192.0.2.21:20200\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "overlaps an RTP range"):
                runtime.media_pair(*pair, sip)
            standard.write_text(secondary.replace(interfaces, ";".join(reversed(interfaces.split(";")))),
                                encoding="ascii")
            with self.assertRaisesRegex(ValueError, "common media interface"):
                runtime.media_pair(pair[0], runtime.read_pair_config(standard))
        for invalid in ("inside/192.0.2.20;192.0.2.21", "inside/192.0.2.20;inside/192.0.2.21",
                        "inside/192.0.2.20;outside/192.0.2.20",
                        "inside/192.0.2.20!198.51.100.20;outside/192.0.2.21!198.51.100.20",
                        "outside/192.0.2.20!127.0.0.1", "outside:1/192.0.2.20", "outside/any"):
            with self.subTest(interface=invalid), self.assertRaises(ValueError):
                runtime.media_interfaces(invalid)

    def test_standard_pair_rejects_ambiguous_relay_configuration(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "rtpengine.conf"
            path.write_text("[DEFAULT]\nlisten-ng=127.0.0.1:2224\n[rtpengine]\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "one explicit rtpengine section"):
                runtime.read_pair_config(path)
            path.write_text("[rtpengine]\nport-min=20000\nport-min=22000\n", encoding="utf-8")
            with self.assertRaises(runtime.ConfigError):
                runtime.read_pair_config(path)

    def test_kernel_flag_requires_packet_evidence(self):
        stream = {"flags": ["RTP", "kernelized"], "stats": {"packets": 100}}
        response = {"tags": {"example": {"medias": [{"streams": [stream]}]}}}
        for kernel, user, expected in ((None, None, None), (0, 9, "USERSPACE"),
                                       (9, 9, "MIXED"), (10, 9, "KERNEL")):
            with self.subTest(last_kernel=kernel, last_user=user):
                stream.update({"last kernel packet": kernel, "last user packet": user})
                result, = summarize_session(response, "example")["streams"]
                self.assertEqual(result["forwarding"], expected)

    @unittest.skipUnless(sys.platform == "linux", "requires Linux procfs")
    def test_ng_socket_must_belong_to_the_selected_process(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ng:
            ng.bind(("127.0.0.1", 0))
            port = ng.getsockname()[1]
            own_proc = Path(f"/proc/{os.getpid()}")
            self.assertEqual(os.readlink(own_proc / "fd" / str(ng.fileno())),
                             f"socket:[{ng_socket_inode(own_proc, port)}]")
            child = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"],
                                     stdin=subprocess.PIPE)
            try:
                with self.assertRaisesRegex(ValueError, "does not own"):
                    ping_owned(Path(f"/proc/{child.pid}"), port)
            finally:
                child.communicate(timeout=2)

    def test_ping_rejects_socket_replacement(self):
        with patch("rtpengine_ng.os.path.samestat", return_value=True), \
                patch("rtpengine_ng.Path.stat"), \
                patch("rtpengine_ng.ng_socket_inode", side_effect=("24", "25")), \
                patch("rtpengine_ng.exchange", return_value={"result": "pong"}):
            with self.assertRaisesRegex(ValueError, "replaced its NG socket"):
                ping_owned(Path("/proc/123"), 2223)

    @unittest.skipUnless(sys.platform == "linux", "requires Linux procfs")
    def test_ng_ownership_requires_an_unconnected_listener(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as ng:
            ng.bind(("127.0.0.1", 0))
            port = ng.getsockname()[1]
            ng.connect(("127.0.0.1", 12345))
            with self.assertRaisesRegex(ValueError, "exclusive IPv4 loopback"):
                ng_socket_inode(Path("/proc/self"), port)


if __name__ == "__main__":
    unittest.main()
