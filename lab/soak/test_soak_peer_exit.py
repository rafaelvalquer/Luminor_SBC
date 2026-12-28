"""Exercise the real soak scripts with simulated processes and isolated paths."""

from contextlib import suppress
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest


HERE = Path(__file__).resolve().parent


class SoakPeerExitTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.sbc = self.directory("sbc")
        self.result = self.directory("generator")
        fixtures = self.directory("fixtures")
        sip_input = self.directory("sip")
        children = self.directory("children")
        commands = self.directory("commands")
        self.children = children
        for name in ("p0-uac.xml", "p0-uas.xml", "p0-uas-g729.xml"):
            (sip_input / name).write_text("7000 5500\n")
        (fixtures / "uas.g729").touch()
        self.script(commands / "ip", "exit 0")
        self.script(commands / "ffmpeg", 'touch "${!#}"')
        self.script(commands / "sipp", r'''
trap 'touch "$TEST_CHILDREN/$$.stopped"; exit 0' TERM
printf '%s\n' "$@" > "$TEST_CHILDREN/$$.args"
touch "$TEST_CHILDREN/$$.started"
if [[ ${TEST_IMMEDIATE_FAIL:-} == yes && $PWD == */transcode && $1 == -sf ]]; then
    touch "$TEST_CHILDREN/$$.failed"
    exit 9
fi
if [[ $TEST_WAIT == yes ]]; then
    while true; do
        if [[ $PWD == */transcode && $1 == 192.168.56.20:5060 &&
              -n ${TEST_FAIL_LEG:-} && -f $TEST_FAIL_LEG ]]; then
            touch "$TEST_CHILDREN/$$.failed"
            exit 9
        fi
        sleep 0.05
    done
fi
''')
        (self.root / "docker-mixed-summary.py").write_text("pass\n")
        (self.root / "soak_topology.py").write_bytes((HERE / "soak_topology.py").read_bytes())
        self.env = dict(os.environ, PATH=f"{commands}{os.pathsep}{os.environ['PATH']}",
                        SOAK_FIXTURES=str(fixtures), SOAK_SIP_INPUT=str(sip_input),
                        TEST_CHILDREN=str(children), TEST_WAIT="no")
        self.env.pop("SOAK_SBC_RESULTS", None)

    def directory(self, name):
        path = self.root / name
        path.mkdir()
        return path

    def script(self, path, body):
        path.write_text("#!/bin/bash\n" + body + "\n", encoding="utf-8")
        path.chmod(0o700)

    def copy_launcher(self, name, evidence, replacements=()):
        code = (HERE / name).read_text(encoding="utf-8")
        code = code.replace("cd /evidence\n", 'cd "$TEST_EVIDENCE"\n')
        for old, new in replacements:
            self.assertIn(old, code)
            code = code.replace(old, new)
        script = self.root / name
        script.write_text(code, encoding="utf-8")
        return script, dict(self.env, TEST_EVIDENCE=str(evidence))

    def start_generator(self, *, watch, running, sbc_results=None):
        script, env = self.copy_launcher("docker-mixed-generator.sh", self.result)
        if watch:
            env["SOAK_SBC_RESULTS"] = str(sbc_results or self.sbc)
        if running:
            env["TEST_WAIT"] = "yes"
        process = subprocess.Popen(
            ["bash", str(script), "259200"], env=env, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.reap, process)
        return process

    @staticmethod
    def reap(process):
        # Only processes in the new test session receive the cleanup signal.
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)

    def test_failed_sbc_signals_all_four_load_children(self):
        self.check_failed_sbc(relayed=False)

    def test_relayed_sbc_failure_signals_all_four_load_children(self):
        self.check_failed_sbc(relayed=True)

    def check_failed_sbc(self, *, relayed):
        runtime = self.directory("runtime")
        (runtime / "bin").mkdir()
        (runtime / "lab").mkdir()
        (runtime / "opensips-example.cfg").write_text(
            '    $rtp_relay_peer = "replace-origin replace-session-connection";\n')
        (runtime / "lab" / "rtpengine_ng.py").write_text('print("{}")\n')
        (self.root / "docker-mixed-sample.py").write_text("import time\ntime.sleep(60)\n")
        self.script(self.root / "commands" / "getconf", "echo 8")
        self.script(self.root / "commands" / "ss", "echo 'UNCONN 0 0 192.168.56.20:5060 0.0.0.0:*'")
        self.script(runtime / "bin" / "rtpengine", "while true; do sleep 0.05; done")
        self.script(runtime / "bin" / "opensips", """
if [[ $1 == -C ]]; then exit 0; fi
while [[ ! -e $TEST_FAIL_SIP ]]; do sleep 0.05; done
exit 9
""")
        script, env = self.copy_sbc(runtime)
        fail_sip = self.root / "fail-sip"
        env["TEST_FAIL_SIP"] = str(fail_sip)
        sbc = subprocess.Popen(
            ["bash", str(script), "259200"], env=env, start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.reap, sbc)
        start = time.monotonic()
        while not (self.sbc / "sbc-ready").is_file():
            self.assertIsNone(sbc.poll())
            self.assertLess(time.monotonic() - start, 8)
            time.sleep(.05)
        sbc_results = self.sbc
        if relayed:
            sbc_results = self.directory("sbc-inbox")
            relay = str(HERE / "soak_status_relay.py")
            sender = subprocess.Popen([sys.executable, "-B", relay, "send", "sbc", str(self.sbc),
                                       "--timeout", "16"], stdout=subprocess.PIPE,
                                      start_new_session=True)
            self.addCleanup(self.reap, sender)
            receiver = subprocess.Popen([sys.executable, "-B", relay, "receive", "sbc", str(sbc_results)],
                                        stdin=sender.stdout, start_new_session=True)
            self.addCleanup(self.reap, receiver)
            sender.stdout.close()
            start = time.monotonic()
            while not (sbc_results / "sbc-ready").exists():
                self.assertIsNone(receiver.poll())
                self.assertLess(time.monotonic() - start, 4)
                time.sleep(.05)
        process = self.start_generator(watch=True, running=True, sbc_results=sbc_results)
        start = time.monotonic()
        while len(list(self.children.glob("*.started"))) != 4:
            self.assertIsNone(process.poll())
            self.assertLess(time.monotonic() - start, 8)
            time.sleep(.05)
        fail_sip.touch()
        self.assertEqual(sbc.wait(timeout=8), 1)
        self.assertEqual((self.sbc / "sbc-run-exit-code.txt").read_text().strip(), "1")
        self.assertEqual((self.sbc / "sbc-failed.exit").read_text().strip(), "1")
        self.assertIn('"child":"opensips","exit_code":9', (self.sbc / "child-exit.json").read_text())
        self.assertEqual(process.wait(timeout=8), 75)
        if relayed:
            self.assertEqual(sender.wait(timeout=4), 0)
            self.assertEqual(receiver.wait(timeout=4), 0)
            self.assertEqual((sbc_results / "sbc-failed.exit").read_text().strip(), "1")
        self.assertEqual((self.result / "run-exit-code.txt").read_text().strip(), "75")
        started = {p.stem for p in self.children.glob("*.started")}
        stopped = {p.stem for p in self.children.glob("*.stopped")}
        self.assertEqual(started, stopped)
        with self.assertRaises(ProcessLookupError):
            os.killpg(process.pid, 0)

    def test_stale_marker_does_not_launch_generator(self):
        (self.sbc / "sbc-ready").touch()
        (self.sbc / "sbc-failed.exit").write_text("1\n")
        process = self.start_generator(watch=True, running=True)
        self.assertNotEqual(process.wait(timeout=8), 0)
        self.assertEqual(list(self.children.glob("*.started")), [])

    def test_normal_generator_does_not_wait_for_an_sbc_failure(self):
        (self.sbc / "sbc-ready").touch()
        for watch in (False, True):
            with self.subTest(opt_in=watch):
                self.result = self.directory(f"generator-{watch}")
                process = self.start_generator(watch=watch, running=False)
                self.assertEqual(process.wait(timeout=8), 0)
                self.assertEqual((self.result / "run-exit-code.txt").read_text().strip(), "0")
                with self.assertRaises(ProcessLookupError):
                    os.killpg(process.pid, 0)

    def test_failed_last_leg_stops_the_other_three(self):
        self.check_failed_last_leg(stopped_peer=False)

    def test_failed_last_leg_reaps_a_stopped_peer(self):
        self.check_failed_last_leg(stopped_peer=True)

    def check_failed_last_leg(self, *, stopped_peer):
        fail_leg = self.root / "fail-leg"
        self.env["TEST_FAIL_LEG"] = str(fail_leg)
        process = self.start_generator(watch=False, running=True)
        start = time.monotonic()
        while len(list(self.children.glob("*.started"))) != 4:
            self.assertIsNone(process.poll())
            self.assertLess(time.monotonic() - start, 8)
            time.sleep(.05)
        if stopped_peer:
            bridge_uas, = (path for path in self.children.glob("*.args")
                           if "192.168.56.30" in path.read_text().splitlines())
            pid = int(bridge_uas.stem)
            os.kill(pid, signal.SIGSTOP)
            status = Path(f"/proc/{pid}/status")
            stopped_at = time.monotonic()
            while "State:\tT" not in status.read_text():
                self.assertLess(time.monotonic() - stopped_at, 2)
                time.sleep(.05)
        fail_leg.touch()

        self.assertEqual(process.wait(timeout=4), 9)
        self.assertEqual((self.result / "run-exit-code.txt").read_text().strip(), "9")
        started = {path.stem for path in self.children.glob("*.started")}
        failed = {path.stem for path in self.children.glob("*.failed")}
        stopped = {path.stem for path in self.children.glob("*.stopped")}
        self.assertEqual(len(failed), 1)
        self.assertEqual(stopped, started - failed)
        with self.assertRaises(ProcessLookupError):
            os.killpg(process.pid, 0)

    def test_failure_during_startup_preserves_exit_status(self):
        self.env["TEST_IMMEDIATE_FAIL"] = "yes"
        process = self.start_generator(watch=False, running=True)

        self.assertEqual(process.wait(timeout=4), 9)
        self.assertEqual((self.result / "run-exit-code.txt").read_text().strip(), "9")
        self.assertEqual(len(list(self.children.glob("*.failed"))), 1)
        self.assertEqual(len(list(self.children.glob("*.started"))), 2)
        with self.assertRaises(ProcessLookupError):
            os.killpg(process.pid, 0)

    def test_all_four_headless_sipp_processes_disable_stdin(self):
        process = self.start_generator(watch=False, running=False)
        self.assertEqual(process.wait(timeout=8), 0)
        arguments = [path.read_text().splitlines() for path in self.children.glob("*.args")]
        self.assertEqual(len(arguments), 4)
        for args in arguments:
            self.assertEqual(args.count("-nostdin"), 1)

    def test_generator_uses_preconfigured_lab_addresses(self):
        self.env.update(SOAK_SBC_IP="172.29.211.20", SOAK_UAC_IP="172.29.211.10",
                        SOAK_BRIDGE_UAS_IP="172.29.211.30", SOAK_TRANSCODE_UAS_IP="172.29.211.31",
                        SOAK_GENERATOR_INTERFACE="lab0", SOAK_UAS_PRECONFIGURED="1")
        self.script(self.root / "commands" / "ip", '''
[[ $* == "-o -4 addr show dev lab0" ]] || exit 1
printf '1: lab0 inet 172.29.211.30/32\n1: lab0 inet 172.29.211.31/32\n'
''')
        process = self.start_generator(watch=False, running=False)
        self.assertEqual(process.wait(timeout=8), 0)
        arguments = [path.read_text().splitlines() for path in self.children.glob("*.args")]
        clients = [args for args in arguments if args[0] == "172.29.211.20:5060"]
        self.assertEqual(len(clients), 2)
        local = [args[args.index("-i") + 1] for args in arguments]
        self.assertCountEqual(local, ["172.29.211.10", "172.29.211.10", "172.29.211.30", "172.29.211.31"])

    def test_invalid_address_map_stops_before_starting_load(self):
        self.env["SOAK_UAC_IP"] = "192.168.56.20"
        process = self.start_generator(watch=False, running=False)
        self.assertNotEqual(process.wait(timeout=8), 0)
        self.assertEqual(list(self.children.glob("*.started")), [])

    def copy_sbc(self, runtime):
        return self.copy_launcher("docker-mixed-sbc.sh", self.sbc, (
            ("runtime=/runtime", f'runtime="{runtime}"'),
            ("/generator-results/run-exit-code.txt", str(self.result / "run-exit-code.txt")),
        ))

    def test_sbc_failure_before_ready_publishes_marker(self):
        runtime = self.directory("runtime")
        script, env = self.copy_sbc(runtime)
        result = subprocess.run(
            ["bash", str(script), "259200"], env=env, capture_output=True, timeout=8)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.sbc / "sbc-failed.exit").read_text().strip(), str(result.returncode))
        self.assertFalse((self.sbc / "sbc-failed.exit.tmp").exists())
        self.assertFalse((self.sbc / "sbc-ready").exists())


if __name__ == "__main__":
    unittest.main()
