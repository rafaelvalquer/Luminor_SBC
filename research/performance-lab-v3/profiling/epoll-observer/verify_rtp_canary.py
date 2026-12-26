#!/usr/bin/env python3
"""Compara o encaminhamento de PCMA com e sem o observador, em loopback privado."""

import argparse
from contextlib import ExitStack
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "multi-instance"))
from verify_ng_deferred_cleanup import OwnershipError, frames
from verify_ng_deferred_cleanup_wire import (
    FIRST_MEDIA, LAST_MEDIA, NG_PORT, FixtureBackend, netns,
    ng_socket_inodes, require_loopback, require_no_default, stop_owned,
)

PARENT_SCOPE = "LUMINOR_EPOLL_CANARY_PARENT_NETNS"


def run_arm(binary, observer, output, scope, argv):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("LD_", "LUMINOR_EPOLL_OBSERVER_"))}
    env["LD_LIBRARY_PATH"] = str(binary.parent.parent / "lib")
    arm = "observed" if observer else "control"
    if observer:
        env.update(LD_PRELOAD=str(observer), LUMINOR_EPOLL_OBSERVER_EXE=str(binary),
                   LUMINOR_EPOLL_OBSERVER_OUTPUT=str(output / "observed.tsv"))
    evidence = []
    with ExitStack() as stack:
        with (output / f"{arm}.log").open("xb") as log:
            proc = subprocess.Popen(argv, cwd=output, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            pidfd = os.pidfd_open(proc.pid)
        except OSError:
            proc.kill()
            proc.wait(timeout=4)
            raise
        stack.callback(os.close, pidfd)
        stack.callback(stop_owned, proc, pidfd)
        backend = FixtureBackend(proc, binary, stack, evidence, scope)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            backend.proof_guard(require_socket=False)
            if ng_socket_inodes():
                try:
                    if backend.healthy():
                        break
                except TimeoutError:
                    pass
            time.sleep(0.05)
        else:
            raise OwnershipError(f"{arm}: listener NG não respondeu na janela de prontidão.")
        if backend.list_calls():
            raise OwnershipError(f"{arm}: o daemon precisa iniciar vazio.")
        target, survivor = backend.create(0), backend.create(1)
        backend.freeze()
        for start in (1, 21, 41, 61):
            expected = frames(start)
            if backend.forward(survivor, expected) != expected:
                raise OwnershipError(f"{arm}: PCMA antes do teardown divergiu.")
        if set(backend.list_calls()) != {target.call_id, survivor.call_id}:
            raise OwnershipError(f"{arm}: inventário NG divergiu.")
        tasks = {int(task.name): (task / "comm").read_text().strip()
                 for task in Path(f"/proc/{proc.pid}/task").iterdir()}
        if observer and not any(line.endswith(f" {observer}") for line in
                                Path(f"/proc/{proc.pid}/maps").read_text().splitlines()):
            raise OwnershipError("A biblioteca do observador não consta nos mapas do daemon.")
    if ng_socket_inodes() or {p.name for p in Path("/proc").iterdir() if p.name.isdecimal()} != {"1"}:
        raise OwnershipError(f"{arm}: processo ou socket NG residual.")
    return {"pid": proc.pid, "tasks": tasks, "pcma_packets": backend.relayed_packets,
            "exit_code": proc.returncode, "ng_evidence": evidence}


def verify_report(path, arm):
    header, *rows, footer = path.read_text().splitlines()
    if (header != f"schema\tepoll-wait-summary-v1\tpid\t{arm['pid']}"
            or footer != "end\treported\t5\tomitted\t0\tdropped\t0"):
        raise ValueError("PID ou cobertura do resumo epoll divergiu.")
    pollers = {tid: name for tid, name in arm["tasks"].items() if name in {"poller", "cpoller"}}
    samples = list(csv.DictReader(rows, delimiter="\t"))
    if len(samples) != 5 or {int(row["tid"]): row["name"] for row in samples} != pollers:
        raise ValueError("TIDs do relatório divergem dos pollers do daemon.")
    media = [row for row in samples if row["name"] == "poller"]
    control = [row for row in samples if row["name"] == "cpoller"]
    if (len(media) != 4 or len(control) != 1 or int(control[0]["ready"]) == 0
            or not any(int(row["ready"]) > 0 for row in media)):
        raise ValueError("O relatório não observou prontidão nos pollers de mídia e controle.")
    return {"media": media, "control": control}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    outer = os.environ.pop(PARENT_SCOPE, None)
    scope = netns("self")
    if outer is None:
        tool = shutil.which("unshare")
        if tool is None:
            parser.error("A prova requer util-linux unshare.")
        os.environ[PARENT_SCOPE] = scope
        os.execv(tool, [tool, "--user", "--map-root-user", "--net", "--pid", "--fork",
                        "--kill-child", "--mount-proc", sys.executable, "-B",
                        str(Path(__file__).resolve()), *sys.argv[1:]])
    if scope == outer or os.getpid() != 1 or netns(1) != scope:
        parser.error("A prova requer PID 1 em um namespace de rede novo.")
    require_loopback()
    ip = shutil.which("ip")
    if ip is None:
        parser.error("A prova requer iproute2.")
    require_no_default(ip)
    subprocess.run([ip, "link", "set", "dev", "lo", "up"], check=True, timeout=2)
    require_no_default(ip)
    runtime = args.runtime.resolve(strict=True)
    binary = (runtime / "bin/rtpengine").resolve(strict=True)
    if not binary.is_relative_to(runtime) or not os.access(binary, os.X_OK) or not (runtime / "lib").is_dir():
        parser.error("O bundle deve conter bin/rtpengine executável e lib/.")
    output = args.out.resolve()
    output.mkdir(mode=0o700)
    argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr",
            "--interface=127.0.0.1", f"--listen-ng=127.0.0.1:{NG_PORT}", "--table=-1",
            f"--port-min={FIRST_MEDIA}", f"--port-max={LAST_MEDIA}",
            "--num-threads=4", "--poller-per-thread"]
    with binary.open("rb") as artifact:
        binary_hash = hashlib.file_digest(artifact, "sha256").hexdigest()
    result = {"status": "FAIL", "args": argv, "rtpengine_sha256": binary_hash,
              "observer_source_sha256": hashlib.sha256((HERE / "epoll_observer.c").read_bytes()).hexdigest(),
              "outer_netns": outer, "inner_netns": scope}
    try:
        with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="luminor-epoll-") as temp:
            observer = Path(temp) / "observer.so"
            subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-Wpedantic",
                            "-shared", "-fPIC", "-pthread", str(HERE / "epoll_observer.c"),
                            "-ldl", "-o", str(observer)], check=True, timeout=10)
            result["observer_binary_sha256"] = hashlib.sha256(observer.read_bytes()).hexdigest()
            result["control"] = run_arm(binary, None, output, scope, argv)
            result["observed"] = run_arm(binary, observer, output, scope, argv)
        result["epoll"] = verify_report(output / "observed.tsv", result["observed"])
        result["status"] = "PASS"
    except (OSError, ValueError, OwnershipError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
        print(f"Canário RTP: {exc}", file=sys.stderr)
    finally:
        (output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
