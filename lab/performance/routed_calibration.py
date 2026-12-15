"""Calibre PCMA entre Hostinger e Lightsail em rede privada WireGuard."""

import argparse
import base64
import hashlib
import io
import ipaddress
import json
from pathlib import Path
import queue
import re
import secrets
import shlex
import subprocess
import tarfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HOSTS = {"sbc": "luminor-hostinger-vps", "generator": "luminor-sbc-lab"}
SSH = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
       "-o", "ConnectionAttempts=2", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=5"]


RUNTIME_FILES = ("bin/opensips", "bin/rtpengine", "opensips-example.cfg")


def runtime_index(path):
    if path is None:
        return None
    with path.open(encoding="utf-8") as source:
        value = json.load(source)
    if not isinstance(value, dict) or not isinstance(value.get("diretorio"), str):
        raise ValueError("índice de runtime inválido")
    root = value["diretorio"]
    if not re.fullmatch(r"/var/tmp/luminor-candidate-[0-9a-f]{7}\.[A-Za-z0-9]+/runtime\.[A-Za-z0-9]+", root):
        raise ValueError("use um runtime preparado no diretório privado do candidato")
    hashes = value.get("sha256")
    if not isinstance(hashes, dict) or set(hashes) != set(RUNTIME_FILES) or any(
        not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in hashes.values()
    ):
        raise ValueError("índice de runtime exige os três SHA-256 verificados")
    return (root + "\n" + "".join(f"{hashes[name]}  {name}\n" for name in RUNTIME_FILES)).encode("ascii")


def command(role, job, runtime):
    files = {
        "routed_node.sh": HERE / "routed_node.sh",
        "lab/performance/verify_routed_pcma.py": HERE / "verify_routed_pcma.py",
        "lab/verify-mixed-cdr-rtp.py": ROOT / "lab/verify-mixed-cdr-rtp.py",
        "lab/sipp/check-pcma-tones.py": ROOT / "lab/sipp/check-pcma-tones.py",
    }
    if role == "sbc":
        files["routed_sbc.sh"] = HERE / "routed_sbc.sh"
    else:
        files["routed_generator.sh"] = HERE / "routed_generator.sh"
        for scenario in ("p0-uac.xml", "p0-uas.xml"):
            files[scenario] = ROOT / "lab/sipp" / scenario
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
        for name, file in files.items():
            data = file.read_bytes().replace(b"\r\n", b"\n")
            entry = tarfile.TarInfo(name)
            entry.mode, entry.size = 0o600, len(data)
            bundle.addfile(entry, io.BytesIO(data))
        if runtime is not None and role == "sbc":
            entry = tarfile.TarInfo("runtime.index")
            entry.mode, entry.size = 0o600, len(runtime)
            bundle.addfile(entry, io.BytesIO(runtime))
    data = archive.getvalue()
    content = base64.b64encode(data).decode()
    digest = hashlib.sha256(data).hexdigest()
    root = f"/tmp/luminor-routed-{job}"
    unit = f"luminor-perf-{role}-{job}"
    lock = "/run/luminor-p7-native.lock" if role == "sbc" else '"$HOME/luminor-lab/aws-suite.lock"'
    sudo = "" if role == "sbc" else "sudo -n "
    launch = (f"{sudo}systemd-run --quiet --pipe --wait --collect --unit={unit} "
              "-p RuntimeMaxSec=170s -p TimeoutStopSec=15s -p KillMode=control-group "
              "-p TasksMax=96 -p MemoryMax=275M -p LimitFSIZE=64M -p UMask=0077 "
              f"-p WorkingDirectory={root} /usr/bin/flock -n -E 75 {lock} "
              f"/bin/bash {root}/routed_node.sh {role} {job}")
    shell = (f"set -eu; umask 077; mkdir -m 700 {root}; cd {root}; "
             f"printf %s {content} | base64 -d > suite.tar.gz; "
             f"printf '%s  suite.tar.gz\\n' {digest} | sha256sum -c - >&2; "
             f"tar --no-same-owner -xzf suite.tar.gz; exec {launch}")
    return [*SSH, HOSTS[role], "bash -c " + shlex.quote(shell)]


def run(job, evidence, caps, runtime):
    options = subprocess.check_output(["ssh", "-G", HOSTS["sbc"]], text=True, stderr=subprocess.DEVNULL)
    endpoint = ipaddress.IPv4Address(next(line.split()[1] for line in options.splitlines() if line.startswith("hostname ")))
    events = queue.Queue()
    peers = {}
    workers = []

    def collect(role, stream, suffix):
        with (evidence / f"{role}-{suffix}.log").open("w", encoding="utf-8") as log:
            for raw in stream:
                line = raw.strip()
                if not line.startswith("KEY "):
                    log.write(raw)
                    log.flush()
                if suffix == "stdout":
                    events.put((role, line))
        if suffix == "stdout":
            events.put((role, None))

    def send(role, line):
        stream = peers[role].stdin
        stream.write(line + "\n")
        stream.flush()

    def expect(callback, seconds, ended_ok=()):
        till = time.monotonic() + seconds
        while True:
            try:
                role, line = events.get(timeout=max(0, till - time.monotonic()))
            except queue.Empty as error:
                raise TimeoutError("routed-pilot stage timed out") from error
            if line is None:
                if role in ended_ok:
                    continue
                raise RuntimeError(f"{role} ended early")
            if callback(role, line):
                return line

    try:
        for role in HOSTS:
            proc = subprocess.Popen(command(role, job, runtime), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, encoding="utf-8", errors="replace", bufsize=1)
            peers[role] = proc
            for stream, suffix in ((proc.stdout, "stdout"), (proc.stderr, "stderr")):
                worker = threading.Thread(target=collect, args=(role, stream, suffix), daemon=True)
                worker.start()
                workers.append(worker)
        published, ready = {}, set()

        def keyed(role, line):
            if line.startswith("KEY "):
                published[role] = line.split()[1]
            return len(published) == 2

        expect(keyed, 65)
        send("sbc", published["generator"] + " none")
        send("generator", published["sbc"] + f" {endpoint}:51820")

        def running(role, line):
            if line in ("READY SBC", "READY generator"):
                ready.add(role)
            return len(ready) == 2

        expect(running, 20)
        send("generator", "probe")
        probe = expect(lambda role, line: line.startswith("ROUTED "), 16)
        if probe != "ROUTED OK":
            raise RuntimeError("a rota WireGuard privada não estabeleceu")
        print("Rota privada WireGuard e handshake verificados", flush=True)
        stages = [("smoke", 1), (f"cps{caps}", 60 * caps)]
        valid = True
        staged = {}
        for stage, calls in stages:
            if stage != "smoke":
                send("sbc", "record")
                expect(lambda role, line: role == "sbc" and line == "RECORDING", 8)
            send("generator", stage)
            result = expect(lambda role, line: role == "generator" and line.startswith(('{"uac":', 'CASE FAILED ')), 105)
            if not result.startswith("{"):
                raise RuntimeError(result)
            summary = json.loads(result)
            expect(lambda role, line: line == f"CASE OK {stage}", 8)
            send("sbc", "sessions")
            summary["sessions_after"] = int(expect(lambda role, line: line.startswith("SESSIONS "), 8).split()[-1])
            if stage != "smoke":
                send("sbc", f"stop_record-{calls}")
                report = expect(lambda role, line: role == "sbc" and line.startswith("RECORDED "), 12)
                summary["sbc_rtp_sha256"] = report.split()[1]
            if summary["sessions_after"] or any(
                summary[leg]["completed"] != calls or summary[leg]["failed"] or
                summary[leg]["received_media_packets"] != calls * 100 for leg in ("uac", "uas")
            ):
                valid = False
            summary["scope"] = "calibracao"
            summary["status"] = "provisorio"
            (evidence / f"{stage}.provisorio.json").write_text(json.dumps(summary, indent=2) + "\n",
                                                               encoding="utf-8")
            staged[stage] = summary
            if not valid:
                break
        finished = set()

        def reached_teardown(role, line):
            if line == "TEARDOWN OK":
                finished.add(role)
            return finished == set(peers)

        for role in peers:
            send(role, "finish")
        expect(reached_teardown, 15, finished)
        for role, proc in peers.items():
            if proc.wait(timeout=15) != 0:
                raise RuntimeError(f"teardown falhou: {role}")
        if not valid:
            raise RuntimeError(f"{stage} reprovou no controle SIP/RTP")
        for stage, summary in staged.items():
            summary["status"] = "calibracao"
            (evidence / f"{stage}.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
            print(f"{stage} {json.dumps(summary)}", flush=True)
    finally:
        for proc in peers.values():
            try:
                proc.stdin.close()
            except OSError:
                pass
        for proc in peers.values():
            try:
                proc.wait(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        for worker in workers:
            worker.join(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--caps", type=int, choices=(2, 4, 8), required=True)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--sbc-runtime", type=Path, help="índice privado do runtime pareado")
    args = parser.parse_args()
    job = secrets.token_hex(6)
    base = args.evidencias.resolve(strict=True)
    if not base.is_dir() or base.is_relative_to(ROOT):
        parser.error("use um diretório privado de evidências fora do repositório")
    evidence = base / f"routed-{job}"
    evidence.mkdir(mode=0o700)
    print(f"Routed pilot {job}", flush=True)
    try:
        run(job, evidence, args.caps, runtime_index(args.sbc_runtime))
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        (evidence / "falha.txt").write_text(str(exc) + "\n", encoding="utf-8")
        parser.exit(1, f"{exc}\n")
