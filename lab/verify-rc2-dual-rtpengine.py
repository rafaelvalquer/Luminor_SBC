#!/usr/bin/env python3
"""Check RC.2 loading and NG isolation in a disposable Linux namespace."""

import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import time

from rtpengine_ng import exchange


def ping(port, process):
    deadline = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < deadline:
        try:
            if exchange({"command": "ping"}, port=port).get("result") == "pong":
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"RTPengine PID {process.pid} did not answer on NG port {port}")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def mapped_hash(pid, library):
    maps = Path(f"/proc/{pid}/maps").read_text().splitlines()
    rows = [line.split(maxsplit=5) for line in maps]
    loaded = {tuple(row[3:]) for row in rows if len(row) == 6 and "libbcg729.so" in row[5]}
    with library.open("rb") as file:
        identity = os.fstat(file.fileno())
        if len(loaded) != 1:
            raise RuntimeError(f"expected exactly one G.729 ELF for PID {pid}, got {loaded}")
        device, inode, path = loaded.pop()
        major, minor = (int(part, 16) for part in device.split(":"))
        expected = (os.major(identity.st_dev), os.minor(identity.st_dev), identity.st_ino, str(library))
        observed = (major, minor, int(inode), path)
        if observed != expected:
            raise RuntimeError(f"G.729 mapping for PID {pid}: {observed!r}, expected {expected!r}")
        return hashlib.file_digest(file, "sha256").hexdigest()


def make_offer(port, call, rtp_min):
    offer = exchange({
        "command": "offer", "call-id": call, "from-tag": call,
        "sdp": "v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=RC2\r\nc=IN IP4 127.0.0.1\r\n"
               "t=0 0\r\nm=audio 25000 RTP/AVP 18\r\na=rtpmap:18 G729/8000\r\n",
    }, port=port)
    if offer.get("result") != "ok":
        raise RuntimeError(f"NG offer failed on {port}: {offer}")
    audio = next(line for line in offer["sdp"].splitlines() if line.startswith("m=audio "))
    rtp_port = int(audio.split()[1])
    if not rtp_min <= rtp_port <= rtp_min + 99:
        raise RuntimeError(f"RTP port {rtp_port} escaped the instance range")
    return rtp_port


def run(archive, sums, installed):
    verifier = runpy.run_path(str(Path(__file__).resolve().parents[1] / "installer/verify-transcoding-rc2.py"))
    proof, files = verifier["verify"](archive, sums)
    executable = shutil.which("rtpengine")
    if executable is None:
        raise RuntimeError("rtpengine is absent")
    env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
    with ExitStack() as cleanup:
        root = Path(cleanup.enter_context(tempfile.TemporaryDirectory())).resolve()
        release = verifier["INSTALL_BASE"] / proof["version"]
        if installed:
            verifier["check_installation"](release, files)
        for prefix, port, rtp_min in (("reference", 22230, 30000), ("optimized", 22231, 30100)):
            relative = f"{prefix}/lib/libbcg729.so.0"
            library = release / relative if installed else root / relative
            if not installed:
                library.parent.mkdir(parents=True)
                library.write_bytes(files[relative])
            log = cleanup.enter_context((root / f"{prefix}.log").open("w+"))
            process = subprocess.Popen([
                executable, "--config-file=none", "--foreground", "--log-stderr",
                "--interface=127.0.0.1", f"--listen-ng=127.0.0.1:{port}", "--table=-1",
                f"--port-min={rtp_min}", f"--port-max={rtp_min + 99}", "--delete-delay=0",
            ], env={**env, "LD_LIBRARY_PATH": str(library.parent)}, stdout=log, stderr=log)
            cleanup.callback(stop, process)
            try:
                ping(port, process)
                digest = mapped_hash(process.pid, library)
            except (OSError, RuntimeError):
                log.seek(0)
                print(log.read())
                raise
            variant = proof["variants"][prefix]
            if digest != variant["shared_sha256"]:
                raise RuntimeError(f"{prefix} loaded an unexpected SHA-256")
            variant.update(pid=process.pid, ng_port=port, mapped_path=str(library),
                           mapped_sha256=digest,
                           rtp_port=make_offer(port, prefix, rtp_min))

        variants = proof["variants"]
        for prefix, other in (("reference", "optimized"), ("optimized", "reference")):
            port = variants[prefix]["ng_port"]
            own = exchange({"command": "list", "limit": 10}, port=port)
            cross = exchange({"command": "query", "call-id": other}, port=port)
            if own.get("calls") != [prefix] or cross.get("result") != "error":
                raise RuntimeError(f"session escaped its NG instance: {own}, {cross}")
            result = exchange({"command": "delete", "call-id": prefix, "from-tag": prefix}, port=port)
            if result.get("result") != "ok" or exchange({"command": "list", "limit": 10}, port=port).get("calls") != []:
                raise RuntimeError(f"{prefix} left a residual session")
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256sums", type=Path)
    parser.add_argument("--installed", action="store_true", help="run from the verified versioned installation")
    args = parser.parse_args()
    print(json.dumps(run(args.archive, args.sha256sums, args.installed), indent=2, sort_keys=True))
