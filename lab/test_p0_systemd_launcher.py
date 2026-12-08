import importlib.util
from contextlib import ExitStack
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("p0_launcher", Path(__file__).with_name("run-p0-sbc.py"))
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


class P0SystemdLauncherTests(unittest.TestCase):
    def test_registers_service_in_named_namespace_and_stops_it(self):
        ns = Path("/run/netns/luminor-verify")
        log = Path("/var/lib/luminor-verify/opensips.log")
        with patch.object(launcher.subprocess, "check_output", side_effect=["not-found\n", "loaded\n"]), \
                patch.object(launcher.subprocess, "run") as run, ExitStack() as stack:
            launcher.start_engine(stack, ["/usr/sbin/opensips", "-F"], log, ns)
            start = run.call_args.args[0]
            self.assertIn(f"--property=NetworkNamespacePath={ns}", start)
            self.assertNotIn("--wait", start)
            self.assertEqual(start[-3:], ["--", "/usr/sbin/opensips", "-F"])
        self.assertEqual(run.call_args.args[0], ["systemctl", "stop", "luminor-verify-opensips.service"])

    def test_cleans_up_after_registration_failure_and_preserves_existing_unit(self):
        ns = Path("/run/netns/luminor-verify")
        log = Path("/var/lib/luminor-verify/opensips.log")
        failure = subprocess.TimeoutExpired("systemd-run", 30)
        with patch.object(launcher.subprocess, "check_output", side_effect=["not-found\n", "loaded\n"]), \
                patch.object(launcher.subprocess, "run", side_effect=[failure, None]) as run:
            with self.assertRaises(subprocess.TimeoutExpired), ExitStack() as stack:
                launcher.start_engine(stack, ["/usr/sbin/opensips"], log, ns)
        self.assertEqual(run.call_args.args[0], ["systemctl", "stop", "luminor-verify-opensips.service"])
        with patch.object(launcher.subprocess, "check_output", return_value="loaded\n"), \
                patch.object(launcher.subprocess, "run") as run, self.assertRaises(RuntimeError), ExitStack() as stack:
            launcher.start_engine(stack, ["/usr/sbin/opensips"], log, ns)
        run.assert_not_called()

    def test_rejects_invalid_namespace_name_before_accessing_systemd(self):
        with self.assertRaisesRegex(ValueError, "named Luminor lab namespace"):
            launcher.checked_lab_namespace("../host")


if __name__ == "__main__":
    unittest.main()
