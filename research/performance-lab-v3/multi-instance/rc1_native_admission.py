#!/usr/bin/env python3
"""Pré-admissão nativa para o rootfs confiável da bancada RC.1."""
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys


CONTEXT = Path("/run/luminor-rc1-native/host-context.json")
NAMESPACES = ("pid", "net", "mnt", "uts", "ipc", "cgroup")
MAX_CONTEXT_BYTES = 4096


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_context():
    fd = os.open(CONTEXT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        require(stat.S_ISREG(metadata.st_mode) and metadata.st_uid == 0
                and not metadata.st_mode & 0o022, "descritor do host sem proteção de escrita")
        require(os.fstatvfs(source.fileno()).f_flag & os.ST_RDONLY,
                "descritor do host fora de montagem somente leitura")
        data = source.read(MAX_CONTEXT_BYTES + 1)
    require(len(data) <= MAX_CONTEXT_BYTES, "descritor do host excede o tamanho permitido")
    context = json.loads(data)
    hosts = context["host_namespaces"]
    cpus = context["sbc_cpus"]
    require(set(hosts) == set(NAMESPACES), "inventário do host incompleto")
    for namespace, identity in hosts.items():
        prefix = f"{namespace}:["
        require(isinstance(identity, str) and identity.startswith(prefix) and identity.endswith("]")
                and identity[len(prefix):-1].isdigit(), "identidade de namespace inválida")
    require(isinstance(cpus, list) and cpus and all(type(cpu) is int and 0 <= cpu < 1024
                for cpu in cpus) and cpus == sorted(set(cpus)), "orçamento de CPU inválido")
    return hosts, set(cpus)


def validate_namespaces(hosts, inspect_init):
    require(Path("/proc/1/comm").read_text().strip() == "systemd", "PID 1 não é systemd")
    for name in NAMESPACES:
        service = os.readlink(f"/proc/self/ns/{name}")
        require(hosts[name] != service, f"namespace {name} coincide com o host")
        if inspect_init:
            init = os.readlink(f"/proc/1/ns/{name}")
            require(hosts[name] != init, f"namespace {name} do PID 1 coincide com o host")
            # ProtectSystem pode criar uma montagem própria para a unidade.
            if name != "mnt":
                require(init == service, f"namespace {name} da unidade diverge do PID 1")


def parse_cpu_list(value):
    cpus = set()
    for part in value.split(","):
        limits = part.split("-", 1)
        first, last = int(limits[0]), int(limits[-1])
        require(0 <= first <= last < 1024, "cpuset efetivo fora do intervalo")
        cpus.update(range(first, last + 1))
    return cpus


def validate_cpu_budget(pid, cpus):
    record = Path(f"/proc/{pid}/cgroup").read_text().strip()
    require(record.startswith("0::/"), "hierarquia cgroup v2 ausente")
    group = PurePosixPath(record.removeprefix("0::"))
    require(".." not in group.parts, "cgroup fora da árvore delegada")
    root = Path("/sys/fs/cgroup")
    directory = root.joinpath(*group.parts[1:])
    require(directory.is_dir(), "cgroup efetivo indisponível")
    # Se o controller não estiver habilitado no serviço, o cpuset é herdado.
    while directory != root and not (directory / "cpuset.cpus.effective").is_file():
        directory = directory.parent
    effective = parse_cpu_list((directory / "cpuset.cpus.effective").read_text().strip())
    require(effective == cpus and os.sched_getaffinity(pid) == cpus,
            f"cpuset ou afinidade divergente no PID {pid}")


def ip_json(*args):
    return json.loads(subprocess.check_output(
        ["/usr/sbin/ip", "-j", *args], timeout=5, text=True))


def validate_network():
    links = ip_json("link", "show")
    require(len(links) == 1 and links[0]["ifname"] == "lo"
            and "LOOPBACK" in links[0]["flags"], "rede fora do loopback")
    for family in ("-4", "-6"):
        for route in ip_json(family, "route", "show", "table", "all"):
            require(route.get("dev") == "lo" and route.get("dst") not in (None, "default"),
                    f"rota não permitida na família {family}")


def validate_execution(*, inspect_init):
    hosts, cpus = read_context()
    validate_namespaces(hosts, inspect_init)
    if inspect_init:
        validate_cpu_budget(1, cpus)
        validate_cpu_budget(os.getpid(), cpus)
    else:
        # O preflight privilegiado já verificou o cpuset da unidade.
        # O launcher mantém o acesso ao sysfs restrito e verifica sua máscara real.
        require(os.sched_getaffinity(0) == cpus, "afinidade divergente no launcher")
    validate_network()
    return cpus


def main():
    try:
        require(os.geteuid() == 0, "a pré-admissão exige o supervisor da bancada")
        cpus = validate_execution(inspect_init=True)
    except (KeyError, OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Pré-admissão RC.1 recusada: {error}", file=sys.stderr)
        return 1
    print(f"PASS_RC1_NATIVE_ADMISSION cpu={','.join(map(str, sorted(cpus)))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
