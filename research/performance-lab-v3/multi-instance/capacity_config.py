"""Contrato de topologia P4 com orçamento de CPU e shards SIPp."""
from dataclasses import asdict, dataclass
from pathlib import Path

from bridge_config import Daemon, render_sets
from plan import allocate


RC1_EXPANDED_POOLS = {1640: (24000, 32207), 2000: (22400, 32399), 2400: (19000, 31253)}


@dataclass(frozen=True)
class CapacityLayout:
    daemons: tuple[Daemon, ...]
    trunk_sets: dict[str, int]
    targets: dict[int, int]
    native: bool

    @property
    def shard_count(self) -> int:
        return len(self.trunk_sets)

    def render(self, config: str) -> str:
        return render_sets(config, self.daemons, self.trunk_sets)

    def evidence(self) -> dict:
        return {"daemons": [asdict(daemon) for daemon in self.daemons],
                "selection": "opensips_native" if self.native else "trunk_affinity",
                "ingress_trunk_sets": self.trunk_sets, "calls_target_by_ng_port": self.targets}


def capacity_layout(cpus: list[int], instances: int, calls: int, *, native: bool = False,
                    port_reserve_pct: int = 25, shards: int | None = None,
                    rc1_ports: bool = False) -> CapacityLayout:
    shards = len(cpus) if shards is None else shards
    if shards not in (4, 8) or instances not in (1, 2, 4, 8) or shards % instances or calls < shards or calls % shards:
        raise ValueError("P4 exige quatro ou oito shards, distribuídos igualmente entre instâncias e chamadas")
    if native and instances < 2:
        raise ValueError("a seleção nativa exige dois ou mais sockets no set")
    planned = allocate(cpus, instances, calls, reserve_pct=port_reserve_pct)
    media_plan = planned
    if rc1_ports:
        expanded = calls in RC1_EXPANDED_POOLS and instances == 4
        if (len(cpus) != 4 or instances not in (1, 4) or native or shards != 4
                or (calls > 1500 and not expanded) or port_reserve_pct != 25):
            raise ValueError("RC.1 exige quatro shards, reserva de 25% e até 1.500 chamadas ou c1640/c2000/c2400 em 4×1")
        first, last = RC1_EXPANDED_POOLS[calls] if expanded else (24000, 31503)
        media_plan = allocate(cpus, instances, calls if expanded else 1500,
                              first=first, last=last, reserve_pct=port_reserve_pct, skip_ng=calls == 2400)
    daemons = tuple(
        Daemon(50 if native else row["set"], row["ng_port"], row["port_min"], row["port_max"], tuple(row["cpus"]))
        for row in media_plan["instances"]
    )
    return CapacityLayout(
        daemons, {f"pbx_{index}": daemons[index % instances].set_id for index in range(shards)},
        {row["ng_port"]: row["calls_target"] for row in planned["instances"]},
        native,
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
