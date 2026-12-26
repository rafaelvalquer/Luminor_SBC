"""Contrato de topologia da triagem Bridge P4 com quatro shards fixos."""
from dataclasses import asdict, dataclass
from pathlib import Path

from bridge_config import Daemon, render_sets
from plan import allocate


@dataclass(frozen=True)
class CapacityLayout:
    daemons: tuple[Daemon, ...]
    trunk_sets: dict[str, int]
    targets: dict[int, int]

    def render(self, config: str) -> str:
        return render_sets(config, self.daemons, self.trunk_sets)

    def evidence(self) -> dict:
        return {"daemons": [asdict(daemon) for daemon in self.daemons],
                "ingress_trunk_sets": self.trunk_sets, "calls_target_by_ng_port": self.targets}


def capacity_layout(cpus: list[int], instances: int, calls: int) -> CapacityLayout:
    if len(cpus) != 4 or instances not in (1, 2, 4) or calls < 4 or calls % 4:
        raise ValueError("a triagem P4 exige quatro CPUs, 1/2/4 daemons e chamadas múltiplas de quatro")
    planned = allocate(cpus, instances, calls)
    daemons = tuple(
        Daemon(row["set"], row["ng_port"], row["port_min"], row["port_max"], tuple(row["cpus"]))
        for row in planned["instances"]
    )
    return CapacityLayout(
        daemons, {f"pbx_{index}": daemons[index % instances].set_id for index in range(4)},
        {row["ng_port"]: row["calls_target"] for row in planned["instances"]},
    )


def socket_inode(pid: int, port: int) -> str:
    proc = Path("/proc") / str(pid)
    address = f"0100007F:{port:04X}"
    inodes = {row.split()[9] for row in (proc / "net/udp").read_text().splitlines()[1:]
              if row.split()[1] == address}
    owned = set()
    for fd in (proc / "fd").iterdir():
        try:
            owned.add(fd.readlink().as_posix())
        except FileNotFoundError:
            continue
    if len(inodes) != 1 or f"socket:[{next(iter(inodes))}]" not in owned:
        raise RuntimeError(f"socket NG {port} não pertence exclusivamente ao PID {pid}")
    return next(iter(inodes))
