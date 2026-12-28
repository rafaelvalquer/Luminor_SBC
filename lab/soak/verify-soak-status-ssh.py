"""Exercise the soak status streams over SSH without starting SIP or RTP."""

import argparse
import base64
from contextlib import suppress
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import tempfile
from threading import Thread


RELAY = Path(__file__).with_name("soak_status_relay.py")
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=3"]
REMOTE = """
import concurrent.futures
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

relay = type(sys)("soak_status_relay")
exec(compile(SOURCE, "soak_status_relay.py", "exec"), relay.__dict__)
ready = relay.READY
failed = relay.FAILED
exit_file = relay.EXIT
details = dict(zip(relay.DETAILS, ("2026-01-01T00:00:00Z\\n", "2026-01-01T00:01:00Z\\n", "{}\\n")))

def wait_for(file):
    deadline = time.monotonic() + 12
    while not file.is_file():
        if time.monotonic() >= deadline:
            raise TimeoutError(file.name)
        time.sleep(0.05)

def check(file, expected):
    if file.read_text() != expected:
        raise ValueError(f"unexpected contents in {file.name}")

with tempfile.TemporaryDirectory(prefix="luminor-soak-status-") as root:
    source = Path(root, "source")
    inbox = Path(root, "inbox")
    source.mkdir()
    inbox.mkdir()
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        if ROLE == "sbc":
            announced = threading.Event()
            emit = relay.emit

            def emit_and_notify(files):
                emit(files)
                if ready in files:
                    announced.set()

            relay.emit = emit_and_notify
            (source / ready).touch()
            outbound = pool.submit(relay.send, "sbc", source, 16)
            if not announced.wait(4):
                raise TimeoutError("SBC readiness")
            if FAIL:
                relay.publish(source, failed, "124\\n")
            relay.receive("generator", inbox, sys.stdin)
            check(inbox / exit_file, "75\\n" if FAIL else "0\\n")
            if not FAIL:
                for name, value in details.items():
                    check(inbox / name, value)
                relay.publish(source, relay.SBC_EXIT, "0\\n")
            outbound.result(timeout=5)
        else:
            inbound = pool.submit(relay.receive, "sbc", inbox, sys.stdin)
            wait_for(inbox / ready)
            if FAIL:
                wait_for(inbox / failed)
                check(inbox / failed, "124\\n")
            else:
                for name, value in details.items():
                    relay.publish(source, name, value)
            relay.publish(source, exit_file, "75\\n" if FAIL else "0\\n")
            relay.send("generator", source, 5)
            inbound.result(timeout=10)
    print(json.dumps({"role": ROLE, "synthetic_failure": FAIL, "passed": True}), file=sys.stderr)
"""


def command(host, role, failure, source, lock):
    exercise = f"SOURCE={source!r}\nROLE={role!r}\nFAIL={failure!r}\n" + REMOTE
    encoded = base64.b64encode(exercise.encode()).decode()
    wrapper = f"import base64; exec(base64.b64decode({encoded!r}))"
    remote = "timeout --kill-after=3s 25s python3 -B -c " + shlex.quote(wrapper)
    if lock:
        remote = 'flock -n -E 75 "$HOME/luminor-lab/aws-suite.lock" ' + remote
    return [*SSH, "--", host, remote]


def exercise(sbc, generator, source, failure):
    def forward(reader, writer):
        try:
            for line in reader:
                writer.write(line)
                writer.flush()
        except OSError:
            # Either process reports a closed or truncated status stream.
            pass
        finally:
            with suppress(OSError):
                writer.close()

    processes = []
    with tempfile.TemporaryFile() as logs:
        try:
            for host, role in ((sbc, "sbc"), (generator, "generator")):
                args = command(host, role, failure, source, host == "luminor-sbc-lab")
                processes.append(subprocess.Popen(args, stdin=subprocess.PIPE,
                                                  stdout=subprocess.PIPE, stderr=logs))
            first, second = processes
            workers = [Thread(target=forward, args=(a.stdout, b.stdin), daemon=True)
                       for a, b in ((first, second), (second, first))]
            for worker in workers:
                worker.start()
            codes = [p.wait(timeout=35) for p in processes]
            for worker in workers:
                worker.join(timeout=2)
                if worker.is_alive():
                    raise TimeoutError("SSH relay stream did not close")
            logs.seek(0)
            output = logs.read().decode(errors="replace")
            if codes != [0, 0]:
                raise RuntimeError(f"SSH preflight exited with {codes}\n{output}")
            records = sorted((json.loads(line) for line in output.splitlines()), key=lambda result: result["role"])
            expected = [{"role": role, "synthetic_failure": failure, "passed": True}
                        for role in ("generator", "sbc")]
            if records != expected:
                raise RuntimeError("missing or unexpected SSH preflight confirmations")
            return records
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
                process.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sbc", help="SSH alias for the SBC host")
    parser.add_argument("generator", help="SSH alias for the generator host")
    args = parser.parse_args()
    if args.sbc == args.generator:
        parser.error("the SBC and generator must use distinct SSH aliases")
    data = RELAY.read_bytes()
    evidence = {"relay_sha256": hashlib.sha256(data).hexdigest(),
                "normal": exercise(args.sbc, args.generator, data.decode(), False),
                "failure": exercise(args.sbc, args.generator, data.decode(), True)}
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
