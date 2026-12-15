"""Pare somente a unidade da rodada quando o canal do controlador fechar."""
from pathlib import Path
import os
from select import poll, POLLERR, POLLHUP, POLLNVAL
import select
import stat
import subprocess
import sys


def watch(unit, fd):
    groups = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
    if not any(line.startswith("0::/") and line.rsplit("/", 1)[-1] == unit for line in groups):
        raise ValueError("A unidade solicitada não corresponde ao cgroup do vigia")
    mode = os.fstat(fd).st_mode
    if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)):
        raise ValueError("O vigia exige um canal de controle remoto")
    event_mask = POLLERR | POLLHUP | POLLNVAL | getattr(select, "POLLRDHUP", 0)
    events = poll()
    events.register(fd, event_mask)
    Path("controller-watcher.ready").touch(exist_ok=False)
    while not any(flags & event_mask for _, flags in events.poll()):
        pass
    Path("controller-watcher.disconnected").touch(exist_ok=False)
    subprocess.run(["systemctl", "--no-block", "stop", unit], timeout=5, check=True)


if __name__ == "__main__":
    watch(sys.argv[1], int(sys.argv[2]))
