"""Mantém os locks herdados até o cgroup da auditoria drenar."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def bind_group(group, cpus):
    (group / "cgroup.procs").write_text(str(os.getpid()))
    os.sched_setaffinity(0, cpus)
    if os.sched_getaffinity(0) != cpus:
        raise ValueError("afinidade efetiva divergente no processo filho")


def populated(group):
    events = dict(line.split() for line in (group / "cgroup.events").read_text().splitlines())
    return events["populated"] != "0"


def guard(group, cpus, cwd, fds, argv):
    # Os sinais do grupo também chegam ao auditor. O guard continua vivo durante a drenagem.
    signal.signal(signal.SIGTERM, lambda *_: None)
    signal.signal(signal.SIGINT, lambda *_: None)
    child = subprocess.Popen(argv, cwd=cwd, preexec_fn=lambda: bind_group(group, cpus), pass_fds=fds)
    code = child.wait()
    residual = populated(group)
    if residual:
        print("Aguardando descendentes do auditor antes de liberar a bancada.", file=sys.stderr, flush=True)
        while populated(group):
            time.sleep(1)
    return code if not residual else 125


if __name__ == "__main__":
    options = json.loads(sys.argv[1])
    raise SystemExit(guard(Path(options["group"]), set(options["cpus"]),
                           options["cwd"], tuple(options["fds"]), sys.argv[2:]))
