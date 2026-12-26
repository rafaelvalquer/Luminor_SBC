from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rtpengine_rc2 as startup


RUNTIME = Path(__file__).resolve().parents[1] / "installer/rtpengine-runtime.py"
ROOT_PID = 123
NETNS = "net:[4026531234]"


class Rc2StartupTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.proc = root / str(ROOT_PID)
        self.proc.mkdir()
        self.config = root / "rc2.conf"
        self.instance = startup.INSTANCES["reference"]
        self.config.write_text("[rtpengine]\ninterface=127.0.0.1\nlisten-ng=127.0.0.1:22230\n"
                               "port-min=30000\nport-max=30099\ntable=-1\n", encoding="utf-8")
        self.launch = runpy.run_path(str(RUNTIME))["command"]
        self.write_stat(123456)

    def write_stat(self, ticks):
        fields = ["S", *("0" for _ in range(18)), str(ticks)]
        (self.proc / "stat").write_text(f"{ROOT_PID} (rtp) engine) " + " ".join(fields), encoding="ascii")

    def write_argv(self, argv):
        (self.proc / "cmdline").write_bytes(("\0".join(argv) + "\0").encode())

    def launcher_args(self, mode, kernel_unavailable=None):
        globals_ = self.launch.__globals__
        with (patch.dict(globals_, media_binary=lambda: "/usr/sbin/rtpengine",
                         unavailable=lambda *_args: kernel_unavailable),
              patch.dict(globals_["os"].environ, {"LUMINOR_MEDIA_KERNEL_TABLE": "43",
                                                 "LUMINOR_MEDIA_NFT_CHAIN": "luminor_rc2_reference"}, clear=True)):
            return self.launch(self.config, mode, self.instance)[0]

    def mock_process(self, *, inodes=("321", "321"), namespace=NETNS):
        self.enterContext(patch.object(startup, "Path", return_value=self.proc))
        self.enterContext(patch.object(startup.os, "readlink", side_effect=lambda path:
                                         NETNS if path == "/proc/self/ns/net" else namespace))
        self.enterContext(patch.object(startup, "library_identity", return_value=(1, 2, 3)))
        self.enterContext(patch.object(startup, "verify_mapping"))
        self.enterContext(patch.object(startup, "ng_socket_inode", side_effect=inodes))
        return self.enterContext(patch.object(startup, "exchange", return_value={"result": "pong"}))

    def test_effective_arguments_match_legacy_launcher_in_all_modes(self):
        for mode, reason, table in (("USERSPACE", None, -1), ("AUTO", None, 43),
                                    ("AUTO", "kernel unavailable", -1), ("KERNEL", None, 43)):
            with self.subTest(mode=mode, reason=reason):
                args = self.launcher_args(mode, reason)
                self.write_argv(args)
                self.assertEqual(startup.effective_arguments(self.proc, self.instance, mode), (tuple(args), table))
                self.assertEqual(startup.effective_arguments(self.proc, self.instance, None)[1], table)
        kernel = self.launcher_args("KERNEL")
        for mode in ("USERSPACE", "AUTO"):
            with self.subTest(wrong_mode=mode), self.assertRaisesRegex(ValueError, "table or fallback"):
                self.write_argv(kernel)
                startup.effective_arguments(self.proc, self.instance, mode)

    def test_rejects_duplicate_override_or_wrong_arguments(self):
        correct = self.launcher_args("USERSPACE")
        for old, new in (("--port-min=30000", "--port-min=31000"),
                         ("--listen-ng=127.0.0.1:22230", "--listen-ng=0.0.0.0:22230"),
                         ("--config-file=none", "--config-file=/tmp/other.conf"),
                         ("--nftables-chain=", "--nftables-chain=other")):
            self.write_argv([new if arg == old else arg for arg in correct])
            with self.subTest(changed=old), self.assertRaisesRegex(ValueError, "assigned RC.2 resources"):
                startup.effective_arguments(self.proc, self.instance, "USERSPACE")
        for extra in ("--port-min=30000", "--port-min=31000", "-m", "--interface=127.0.0.2"):
            self.write_argv([*correct, extra])
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "duplicate"):
                startup.effective_arguments(self.proc, self.instance, "USERSPACE")

    def test_wait_attests_same_generation_and_socket_after_ping(self):
        self.write_argv(self.launcher_args("USERSPACE"))
        ping = self.mock_process()
        self.assertEqual(startup.wait_ready(ROOT_PID, self.instance, 0, mode="USERSPACE"), {
            "start_ticks": 123456, "network_namespace": NETNS, "table": -1,
            "port_min": 30000, "port_max": 30099,
        })
        ping.assert_called_once_with({"command": "ping"}, port=22230, timeout=1.0)

    def test_wait_rejects_socket_replacement_across_ping(self):
        self.write_argv(self.launcher_args("USERSPACE"))
        self.mock_process(inodes=("321", "432"))
        with self.assertRaisesRegex(ValueError, "socket changed"):
            startup.wait_ready(ROOT_PID, self.instance, 0)

    def test_wait_rejects_foreign_namespace_without_ping(self):
        self.write_argv(self.launcher_args("USERSPACE"))
        ping = self.mock_process(namespace="net:[1]")
        with self.assertRaisesRegex(ValueError, "network namespace"):
            startup.wait_ready(ROOT_PID, self.instance, 0)
        ping.assert_not_called()

    def test_wait_fails_immediately_when_pid_is_reused(self):
        self.write_argv(self.launcher_args("USERSPACE"))
        ping = self.mock_process()

        def replace(_message, **_options):
            self.write_stat(123457)
            return {"result": "pong"}

        ping.side_effect = replace
        with patch.object(startup.time, "sleep") as sleep:
            with self.assertRaisesRegex(ValueError, "changed generation"):
                startup.wait_ready(ROOT_PID, self.instance, 15)
        sleep.assert_not_called()
        ping.assert_called_once()

    def test_wrapper_can_exec_in_the_same_generation(self):
        args = self.launcher_args("AUTO")
        self.write_argv(["/usr/bin/python3", "/usr/lib/luminor/sbc/rtpengine-runtime.py"])
        self.mock_process()
        with patch.object(startup.time, "sleep", side_effect=lambda _delay: self.write_argv(args)) as sleep:
            self.assertEqual(startup.wait_ready(ROOT_PID, self.instance, 15, mode="AUTO")["start_ticks"], 123456)
        sleep.assert_called_once()

    def test_notification_keeps_old_fields_and_fits_512_bytes(self):
        instance = startup.INSTANCES["optimized"]
        evidence = {"start_ticks": (1 << 64) - 1, "network_namespace": "net:[4294967295]",
                    "port_min": 30100, "port_max": 30199, "table": 44}
        invocation = "d" * 32
        with (patch.object(sys, "argv",
                           ["rtpengine_rc2.py", instance.name, "4194304", "--wait", "15", "--notify"]),
              patch.dict(startup.os.environ, {"INVOCATION_ID": invocation, "LUMINOR_MEDIA_MODE": "KERNEL"}),
              patch.object(startup, "wait_ready", return_value=evidence) as wait,
              patch.object(startup.os, "execv") as notify,
              redirect_stdout(StringIO())):
            startup.main()
        wait.assert_called_once_with(4194304, instance, 15, mode="KERNEL")
        payload = notify.call_args.args[1][1].removeprefix("--status=")
        self.assertLessEqual(len(payload.encode()), 512)
        self.assertEqual(json.loads(payload), {
            "instance": "optimized", "pid": 4194304, "ng_port": 22231, "sha256": instance.digest,
            "path": str(instance.library), "version": startup.RELEASE.name, "invocation_id": invocation, **evidence,
        })
