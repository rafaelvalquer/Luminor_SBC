"""Inventário Linux para reservas conservadoras de CPU, SMT, cache e memória."""

from __future__ import annotations

import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess


def parse_cpu_list(text: str) -> set[int]:
    """Converte a lista de CPUs usada por sysfs, cpuset e taskset."""
    result = set()
    for part in text.strip().split(","):
        match = re.fullmatch(r"([0-9]+)(?:-([0-9]+))?", part)
        if match is None:
            raise ValueError(f"lista de CPUs inválida: {text!r}")
        first = int(match[1])
        last = int(match[2]) if match[2] is not None else first
        if first > last:
            raise ValueError(f"intervalo de CPUs invertido: {part}")
        result.update(range(first, last + 1))
    return result


def _read_optional(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None


def _lscpu() -> dict[str, str]:
    wanted = {
        "architecture", "model name", "cpu(s)", "on-line cpu(s) list", "thread(s) per core",
        "core(s) per socket", "socket(s)", "hypervisor vendor", "virtualization type",
        "l3 cache", "numa node(s)",
    }
    try:
        output = subprocess.run(
            ["lscpu", "--json"], check=True, capture_output=True, text=True, timeout=2,
            env={**os.environ, "LC_ALL": "C"},
        )
        rows = json.loads(output.stdout)["lscpu"]
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return {}
    return {
        key: row["data"] for row in rows
        if (key := row["field"].rstrip(":").casefold()) in wanted
    }


def _source(cpuinfo: str, lscpu: dict[str, str], kernel_release: str) -> str:
    flags = {
        token
        for line in cpuinfo.splitlines()
        if line.split(":", 1)[0].strip().lower() in ("flags", "features")
        for token in line.partition(":")[2].split()
    }
    if ("hypervisor" in flags or lscpu.get("hypervisor vendor")
            or lscpu.get("virtualization type") in {"full", "para", "paravirtualized"}
            or "microsoft" in kernel_release.casefold()):
        return "linux-guest"
    if flags:
        return "linux-native"
    return "linux-unverified"


def _l3(cpu_dir: Path) -> tuple[int, ...] | None:
    caches = set()
    for cache in (cpu_dir / "cache").glob("index*"):
        if _read_optional(cache / "level") != "3":
            continue
        shared = _read_optional(cache / "shared_cpu_list")
        if shared is not None:
            caches.add(tuple(sorted(parse_cpu_list(shared))))
    if len(caches) > 1:
        raise ValueError(f"grupos L3 divergentes em {cpu_dir.name}")
    return next(iter(caches), None)


def _cores(sysfs: Path, online: set[int], allowed: set[int]) -> list[dict]:
    groups: dict[tuple[int, int], dict] = {}
    for cpu in sorted(online):
        cpu_dir = sysfs / f"cpu{cpu}"
        topology = cpu_dir / "topology"
        package = int((topology / "physical_package_id").read_text(encoding="utf-8"))
        core = int((topology / "core_id").read_text(encoding="utf-8"))
        siblings = parse_cpu_list((topology / "thread_siblings_list").read_text(encoding="utf-8"))
        if min(package, core) < 0 or cpu not in siblings:
            raise ValueError(f"identidade ou irmãos SMT inválidos para CPU {cpu}")
        l3 = _l3(cpu_dir)
        if l3 is not None and not (siblings & online) <= set(l3):
            raise ValueError(f"cache L3 não cobre o núcleo da CPU {cpu}")
        entry = {
            "package": package, "core": core, "threads": sorted(siblings),
            "eligible": siblings <= allowed, "l3_shared": list(l3) if l3 is not None else None,
        }
        if groups.setdefault((package, core), entry) != entry:
            raise ValueError(f"topologia divergente entre irmãos SMT da CPU {cpu}")

    seen_threads = set()
    shared_l3: dict[int, tuple[int, ...]] = {}
    for entry in groups.values():
        siblings = set(entry["threads"])
        if seen_threads & siblings:
            raise ValueError("uma CPU pertence a mais de um núcleo informado pelo kernel")
        seen_threads.update(siblings)
        if entry["l3_shared"] is not None:
            l3 = tuple(entry["l3_shared"])
            for cpu in l3:
                if shared_l3.setdefault(cpu, l3) != l3:
                    raise ValueError("grupos L3 sobrepostos e inconsistentes")
    return list(groups.values())


def _cgroup_mount(proc: Path) -> tuple[Path, PurePosixPath]:
    for line in (proc / "self/mountinfo").read_text(encoding="utf-8").splitlines():
        left, _, right = line.partition(" - ")
        fields = left.split()
        if right.startswith("cgroup2 "):
            mount, root = (
                re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), value)
                for value in (fields[4], fields[3])
            )
            return Path(mount), PurePosixPath(root)
    raise ValueError("montagem cgroup v2 não localizada")


def _current_cgroup(proc: Path, mount: Path, root: PurePosixPath) -> tuple[Path, str]:
    path = next(
        (line.split(":", 2)[2] for line in (proc / "self/cgroup").read_text(encoding="utf-8").splitlines()
         if line.startswith("0::")),
        None,
    )
    if path is None:
        raise ValueError("grupo de controle v2 do processo não localizado")
    membership = PurePosixPath(path)
    if not membership.is_absolute() or ".." in membership.parts:
        raise ValueError("caminho de cgroup inválido")
    if membership.is_relative_to(root):
        group = mount.joinpath(*membership.relative_to(root).parts)
    elif membership == PurePosixPath("/"):
        group = mount
    else:
        raise ValueError("cgroup do processo fora da hierarquia montada")
    return _cgroup_path(group, mount), str(membership)


def _cgroup_path(path: Path, mount: Path) -> Path:
    if not path.is_absolute():
        raise ValueError("o caminho do cgroup precisa ser absoluto")
    try:
        path = path.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ValueError(f"diretório cgroup indisponível: {path}") from exc
    if not path.is_dir() or not path.is_relative_to(mount) or path.stat().st_dev != mount.stat().st_dev:
        raise ValueError(f"cgroup fora da hierarquia montada: {path}")
    return path


def _cgroup_limits(group: Path, mount: Path) -> dict:
    quotas, limits, thresholds, headroom = [], [], [], []
    cpus = None
    while True:
        mask = _read_optional(group / "cpuset.cpus.effective")
        if mask is not None:
            parsed = parse_cpu_list(mask) if mask else set()
            cpus = parsed if cpus is None else cpus & parsed
        if cpu_max := _read_optional(group / "cpu.max"):
            quota, period = cpu_max.split()
            if quota != "max":
                if min(int(quota), int(period)) <= 0:
                    raise ValueError("quota de CPU do cgroup inválida")
                quotas.append(int(quota) / int(period))
        for attr, values in (("memory.max", limits), ("memory.high", thresholds)):
            memory_bound = _read_optional(group / attr)
            if memory_bound not in (None, "max"):
                limit = int(memory_bound)
                usage = int((group / "memory.current").read_text(encoding="utf-8"))
                if min(limit, usage) < 0:
                    raise ValueError("limite ou uso de memória do cgroup inválido")
                values.append(limit)
                headroom.append(max(0, limit - usage))
        if group == mount:
            break
        group = group.parent

    return {
        "cpus": cpus, "cpu_quota": min(quotas, default=None),
        "memory_limit_bytes": min(limits, default=None),
        "memory_high_bytes": min(thresholds, default=None),
        "memory_headroom_bytes": min(headroom, default=None),
    }


def discover(
    *,
    sysfs: Path = Path("/sys/devices/system/cpu"),
    proc: Path = Path("/proc"),
    cgroup_root: Path | None = None,
    delegated_cgroup: Path | None = None,
    affinity: set[int] | None = None,
    core_limit: int | None = None,
    probe_lscpu: bool = True,
) -> dict:
    """Observa recursos locais e, quando informado, do grupo que executará a carga.

    A afinidade do coordenador e os cpusets limitam as CPUs herdadas.
    Quotas e memória seguem a hierarquia do grupo de execução.
    Em guests, os irmãos são grupos de co-reserva.
    """
    online = parse_cpu_list((sysfs / "online").read_text(encoding="utf-8"))
    affinity = set(os.sched_getaffinity(0)) if affinity is None else set(affinity)
    cgroup_root, mount_root = (
        _cgroup_mount(proc) if cgroup_root is None else (cgroup_root, PurePosixPath("/"))
    )
    cgroup_root = cgroup_root.resolve(strict=True)
    current, membership = _current_cgroup(proc, cgroup_root, mount_root)
    current_limits = _cgroup_limits(current, cgroup_root)
    limits = current_limits
    scope = {"membership": membership, "mount_root": str(mount_root)}
    if delegated_cgroup is not None:
        target = _cgroup_path(delegated_cgroup, cgroup_root)
        if not (target / "cgroup.procs").is_file():
            raise ValueError(f"diretório delegado sem cgroup.procs: {target}")
        limits = _cgroup_limits(target, cgroup_root)
        scope["delegated_path"] = str(target)
    allowed = affinity & online
    for mask in (current_limits["cpus"], limits["cpus"]):
        if mask is not None:
            allowed &= mask
    if not allowed:
        raise ValueError("nenhuma CPU efetiva para o processo")

    cores = _cores(sysfs, online, allowed)
    if core_limit is not None:
        if type(core_limit) is not int or core_limit <= 0:
            raise ValueError("o limite explícito de núcleos deve ser inteiro e positivo")
        available = [entry for entry in cores if entry["eligible"]]
        for entry in available[core_limit:]:
            entry["eligible"] = False

    lscpu = _lscpu() if probe_lscpu else {}
    cpuinfo = (proc / "cpuinfo").read_text(encoding="utf-8")
    source = _source(cpuinfo, lscpu, _read_optional(proc / "sys/kernel/osrelease") or "")
    meminfo = (proc / "meminfo").read_text(encoding="utf-8")
    memory = re.search(r"^MemAvailable:\s+(\d+) kB$", meminfo, re.MULTILINE)
    if memory is None:
        raise ValueError("MemAvailable não encontrada no inventário Linux")
    mem_available = int(memory[1]) * 1024
    if limits["memory_headroom_bytes"] is not None:
        mem_available = min(mem_available, limits["memory_headroom_bytes"])

    l3_groups = sorted({tuple(entry["l3_shared"]) for entry in cores if entry["l3_shared"] is not None})
    return {
        "source": source,
        "physical_verified": source == "linux-native",
        "online_cpus": sorted(online),
        "allowed_cpus": sorted(allowed),
        "cores": cores,
        "core_limit": core_limit,
        "l3_groups": [list(group) for group in l3_groups],
        "lscpu": lscpu,
        "cpu_quota": limits["cpu_quota"],
        "memory_limit_bytes": limits["memory_limit_bytes"],
        "memory_high_bytes": limits["memory_high_bytes"],
        "available_memory_bytes": mem_available,
        "cgroup": scope,
    }


def reserve_cpus(topology: dict, cpus: list[int], *, require_physical: bool = False) -> tuple[int, ...]:
    """Valida CPUs de trabalho e retorna todas as threads dos núcleos reservados."""
    if require_physical and not topology["physical_verified"]:
        raise ValueError("topologia física não comprovada para a reserva solicitada")
    if not cpus or any(type(cpu) is not int or cpu < 0 for cpu in cpus) or len(set(cpus)) != len(cpus):
        raise ValueError("a reserva exige CPUs distintas e válidas")
    allowed = set(topology["allowed_cpus"])
    requested = set(cpus)
    if not requested <= allowed:
        raise ValueError(f"CPUs fora da afinidade efetiva: {sorted(requested - allowed)}")
    quota = topology["cpu_quota"]
    if quota is not None and len(requested) > quota:
        raise ValueError(f"quota de CPU efetiva insuficiente: {quota:g} CPUs")

    reserved = set()
    for core in topology["cores"]:
        siblings = set(core["threads"])
        if requested & siblings:
            if not core["eligible"] or not siblings <= allowed:
                raise ValueError(f"núcleo {core['package']}:{core['core']} não está integralmente reservável")
            reserved.update(siblings)
    if not requested <= reserved:
        raise ValueError(f"CPUs sem topologia verificada: {sorted(requested - reserved)}")
    return tuple(sorted(reserved))


def validate_memory(topology: dict, requested_bytes: int, existing_bytes: int = 0) -> None:
    """Valida orçamento de RAM sem contabilizar swap ou prometer memória futura."""
    if any(type(value) is not int or value < 0 for value in (requested_bytes, existing_bytes)):
        raise ValueError("as reservas de memória devem ser inteiros não negativos")
    reserved = requested_bytes + existing_bytes
    available = topology["available_memory_bytes"]
    if reserved > available:
        raise ValueError(f"reserva de memória insuficiente: {reserved} bytes solicitados, {available} disponíveis")
