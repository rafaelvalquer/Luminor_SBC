"""Verify mixed CDRs with the generator in a locked Lightsail namespace."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import queue
import re
import shlex
import subprocess
import sys
import tarfile
import threading
import time
from datetime import datetime, timezone

SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
       "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=4", "luminor-sbc-lab"]
FILES = (
    "lab/mixed-cdr-ssh-edge.py", "lab/run-mixed-cdr-generator.sh", "lab/sample-mixed-udp.py",
    "lab/verify-mixed-cdr-rtp.py", "lab/mixed_workload_budget.py", "lab/sipp/check-pcma-tones.py", "lab/sipp/p0-uac.xml",
    "lab/sipp/p0-uas.xml", "lab/sipp/p0-uas-g729.xml",
)
OUTPUTS = ("summary.json", "ended-utc.txt", "capture.log", "mixed.pcap", "udp-sockets.jsonl", "sipp-exits.tsv",
           "bridge/uac.csv", "bridge/uas.csv", "transcode/uac.csv", "transcode/uas.csv")
TONE_HASH = "72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19"


def stage_command(root, tone, remote, seconds):
    fixture = tone.read_bytes()
    if hashlib.sha256(fixture).hexdigest() != TONE_HASH:
        raise RuntimeError("wrong G.729 fixture")
    bundle = io.BytesIO()
    with tarfile.open(fileobj=bundle, mode="w:gz") as output:
        def add(name, data):
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            entry.mode = 0o600
            output.addfile(entry, io.BytesIO(data))
        for name in FILES:
            add(name, (root / name).read_bytes().replace(b"\r\n", b"\n"))
        add("generator.sh", Path(__file__).with_name("run-mixed-cdr-ssh-generator.sh").read_bytes().replace(b"\r\n", b"\n"))
        add("uas.g729", fixture)
    data = bundle.getvalue()
    encoded = base64.b64encode(data).decode("ascii")
    digest = hashlib.sha256(data).hexdigest()
    normalize = shlex.quote(
        "import json,sys; routes=json.load(sys.stdin); "
        "[route.pop('expires', None) for route in routes]; "
        "print(json.dumps(routes,sort_keys=True))"
    )
    route4 = f"ip -j -4 route show default | python3 -c {normalize} | sha256sum"
    route6 = f"ip -j -6 route show default | python3 -c {normalize} | sha256sum"
    shell = (
        f"set -euo pipefail; umask 077; mkdir -m 700 {remote}; cd {remote}; "
        f"printf %s {encoded} | base64 -d > suite.tar.gz; "
        f"printf '%s  suite.tar.gz\n' {digest} | sha256sum -c - >&2; "
        "tar -xzf suite.tar.gz; "
        f'ip -br addr show | LC_ALL=C sort | sha256sum > addresses.before; '
        f'{route4} > route4.before; '
        f'{route6} > route6.before; '
        f'rc=0; timeout --kill-after=5s {seconds + 85} unshare --net bash generator.sh {seconds} {remote} || rc=$?; '
        f'ip -br addr show | LC_ALL=C sort | sha256sum | cmp addresses.before - >&2; '
        f'{route4} | cmp route4.before - >&2; '
        f'{route6} | cmp route6.before - >&2; '
        'printf "HOST_SNAPSHOT_OK\n" >&2; exit "$rc"'
    )
    return 'flock -n -E 75 "$HOME/luminor-lab/aws-suite.lock" sudo -n bash -c ' + shlex.quote(shell)


def connect(sbc, generator, proof, seconds):
    events = queue.Queue()
    processes = {}

    def start(role, command):
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        processes[role] = process

        def read_events():
            with (proof / f"edge-{role}.log").open("wb") as evidence:
                for line in process.stderr:
                    evidence.write(line)
                    evidence.flush()
                    events.put((role, line.rstrip()))
            events.put((role, None))

        threading.Thread(target=read_events, daemon=True).start()
        return process

    def pump(source, destination, label):
        try:
            while line := source.stdout.readline(8192):
                if len(line) == 8192 or not line.endswith(b"\n"):
                    raise ValueError("relay frame crossed length limit")
                destination.stdin.write(line)
                destination.stdin.flush()
        except (OSError, ValueError) as error:
            events.put((label, f"TRANSPORT_ERROR {error}".encode()))
        finally:
            destination.stdin.close()

    seen = set()
    def await_events(expected, timeout):
        deadline = time.monotonic() + timeout
        while not expected <= seen:
            role, line = events.get(timeout=max(0, deadline - time.monotonic()))
            if line is None and role == "generator" and ("generator", b"HOST_SNAPSHOT_OK") not in seen:
                code = processes[role].wait(timeout=5)
                if code == 75:
                    raise RuntimeError("Lightsail test queue is busy")
                raise RuntimeError(f"remote generator exited with {code} before validation")
            if line and line.startswith(b"GENERATOR_EXIT "):
                seen.add((role, b"GENERATOR_DONE"))
            if line and line.startswith((b"TRANSPORT_ERROR ", b"ERROR ")):
                raise RuntimeError(line.decode(errors="replace"))
            seen.add((role, line))

    try:
        first = start("sbc", sbc)
        await_events({("sbc", b"READY sbc")}, 15)
        second = start("generator", generator)
        for a, b, role in ((first, second, "sbc-to-generator"), (second, first, "generator-to-sbc")):
            threading.Thread(target=pump, args=(a, b, role), daemon=True).start()
        await_events({("generator", b"GENERATOR_DONE"), ("generator", b"HOST_SNAPSHOT_OK")}, seconds + 75)
        return second.wait(timeout=10)
    finally:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
        for process in processes.values():
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)


def retrieve(remote, local):
    names = [f"run/{name}" for name in OUTPUTS]
    command = f"sudo -n tar -czf - -C {remote} " + " ".join(names)
    archive = subprocess.check_output([*SSH, command], timeout=35)
    local.mkdir()
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as received:
        if sorted(member.name for member in received.getmembers()) != sorted(names):
            raise RuntimeError("unexpected remote evidence archive")
        for name in (*names[1:], names[0]):
            member = received.getmember(name)
            if not member.isfile() or member.size > 64 * 1024 * 1024:
                raise RuntimeError("unexpected type or size in remote evidence archive")
            target = local / Path(name).relative_to("run")
            target.parent.mkdir(exist_ok=True)
            data = received.extractfile(member).read()
            if name != names[0]:
                target.write_bytes(data)
            else:
                summary = json.loads(data)
                with (local / "mixed.pcap").open("rb") as capture:
                    if hashlib.file_digest(capture, "sha256").hexdigest() != summary["pcap_sha256"]:
                        raise RuntimeError("remote PCAP hash mismatch")
                pending = target.with_suffix(".tmp")
                pending.write_bytes(data)
                pending.replace(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sbc")
    parser.add_argument("proof", type=Path)
    parser.add_argument("remote")
    parser.add_argument("seconds", type=int)
    parser.add_argument("tone", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"/tmp/luminor-mixed-cdr-[0-9a-f]{10}", args.remote) or not 10 <= args.seconds <= 60:
        parser.error("invalid temporary directory or duration")
    if not re.fullmatch(r"luminor-routing-run-[0-9a-f]{10}", args.sbc):
        parser.error("invalid private SBC container name")
    if not (args.proof / "result.ready").is_file() or (args.proof / "generator/run").exists():
        parser.error("wait for the SBC readiness marker and use a fresh generator result directory")
    local = ["docker", "exec", "-i", args.sbc, "python3", "-B", "/src/lab/mixed-cdr-ssh-edge.py",
             "sbc", str(args.seconds)]
    staged = stage_command(Path(__file__).resolve().parents[1], args.tone, args.remote, args.seconds)
    receipt = {"transport": "ssh-stdio-functional", "generator": "luminor-sbc-lab",
               "remote_evidence": args.remote, "phase": "transport"}
    try:
        generator_code = connect(local, [*SSH, staged], args.proof, args.seconds)
        receipt.update(generator_exit=generator_code, phase="artifact-transfer")
        try:
            retrieve(args.remote, args.proof / "generator" / "run")
        except (OSError, RuntimeError, ValueError, tarfile.TarError, subprocess.SubprocessError):
            if generator_code == 0:
                raise
            print(f"Partial generator evidence remains at {args.remote}", file=sys.stderr)
            receipt["phase"] = "partial-remote"
        else:
            receipt["phase"] = "complete"
    finally:
        receipt["recorded_at"] = datetime.now(timezone.utc).isoformat()
        (args.proof / "external-generator.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return generator_code


if __name__ == "__main__":
    sys.exit(main())
