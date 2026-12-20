"""Proteja a reserva de RAM ajustando somente a unidade transitória do ensaio."""
from pathlib import Path
import re
import sys


def available_kib():
    for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        if line.startswith("MemAvailable:"):
            return int(line.split()[1])
    raise ValueError("MemAvailable não está disponível")


def effective_memory_limit(group, root):
    current = root / group.lstrip("/")
    limits = []
    while current.is_relative_to(root):
        try:
            configured = (current / "memory.max").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            if current == root:
                break
            raise
        if configured != "max":
            limits.append(int(configured))
        if current == root:
            break
        current = current.parent
    if not limits:
        raise ValueError("Limite efetivo de memória do cgroup indisponível")
    return min(limits)


def guard_memory(unit, reserve_mib):
    if not re.fullmatch(r"luminor-perf-(?:sbc|generator)-[a-f0-9]{12}\.service", unit):
        raise ValueError("Unidade transitória inválida")
    groups = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
    group, = [line[3:] for line in groups if line.startswith("0::/") and line.rsplit("/", 1)[-1] == unit]
    path = Path("/sys/fs/cgroup", group.lstrip("/"), "memory.max")
    configured = path.read_text(encoding="ascii").strip()
    budget = (available_kib() - reserve_mib * 1024) * 1024
    if budget <= 0:
        raise ValueError("RAM disponível abaixo da reserva")
    limit = budget if configured == "max" else min(budget, int(configured))
    path.write_text(str(limit), encoding="ascii")
    return int(path.read_text(encoding="ascii").strip())


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["effective-memory-limit"]:
            groups = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
            group, = [line[3:] for line in groups if line.startswith("0::/")]
            print(effective_memory_limit(group, Path("/sys/fs/cgroup")))
        else:
            print(guard_memory(sys.argv[1], int(sys.argv[2])))
    except (OSError, ValueError) as error:
        raise SystemExit(f"FAIL_RESOURCE_LIMIT {error}") from error
