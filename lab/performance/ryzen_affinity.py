"""Valide a topologia SMT do guest WSL2 para os ensaios P5."""
import argparse
import json
from pathlib import Path
import re


PROFILES = {
    "4c-4t": (4, 1),
    "8c-8t": (8, 1),
    "12c-12t": (12, 1),
    "4c-8t": (4, 2),
    "8c-16t": (8, 2),
    "12c-24t": (12, 2),
    "generator-p5": (0, 0),
}
GENERATOR_CPUS = (24, 26, 28, 30)
CPU_ROOT = Path("/sys/devices/system/cpu")
CPUSET = Path("/sys/fs/cgroup/cpuset.cpus.effective")


def cpu_list(value):
    cpus = set()
    for group in value.strip().split(","):
        if not re.fullmatch(r"(?:0|[1-9][0-9]?)(?:-(?:0|[1-9][0-9]?))?", group):
            raise ValueError(f"Lista de CPUs inválida: {value!r}")
        bounds = group.split("-")
        start, end = int(bounds[0]), int(bounds[-1])
        span = set(range(start, end + 1))
        if not span or span & cpus:
            raise ValueError(f"Lista de CPUs inválida: {value!r}")
        cpus |= span
    return frozenset(cpus)


def select(profile, effective, root=CPU_ROOT):
    if profile not in PROFILES:
        raise ValueError(f"Perfil de CPU desconhecido: {profile}")
    online = cpu_list((root / "online").read_text())
    if online != frozenset(range(32)):
        raise ValueError("perfil exige as 32 CPUs online do guest WSL2 observado")

    siblings = {}
    for cpu in sorted(online):
        cpus = cpu_list((root / f"cpu{cpu}/topology/thread_siblings_list").read_text())
        first = cpu - cpu % 2
        if cpus != {first, first + 1}:
            raise ValueError(f"pares SMT do guest divergiram na CPU {cpu}: {sorted(cpus)}")
        siblings[cpu] = cpus

    cores, threads_per_core = PROFILES[profile]
    sbc = tuple(range(0, 2 * cores, 2)) if threads_per_core == 1 else tuple(range(2 * cores))
    selected = set(sbc) | set(GENERATOR_CPUS)
    if cpu_list(effective) != selected:
        raise ValueError("cpuset efetivo do contêiner divergiu da afinidade do perfil")
    sbc_groups = {siblings[cpu] for cpu in sbc}
    generator_groups = {siblings[cpu] for cpu in GENERATOR_CPUS}
    if (len(sbc_groups) != cores or len(generator_groups) != len(GENERATOR_CPUS) or
            sbc_groups & generator_groups):
        raise ValueError("contagem ou exclusividade dos grupos SMT do guest divergiu")

    sbc_taskset = ",".join(map(str, sbc))
    if threads_per_core == 2:
        sbc_taskset = f"0-{sbc[-1]}"
    generator_taskset = ",".join(map(str, GENERATOR_CPUS))
    proof = {
        "perfil": profile,
        "topologia": "grupos de threads expostos pelo guest WSL2",
        "cpus_online": sorted(online),
        "cpuset_efetivo": sorted(selected),
        "sbc_cpus": list(sbc),
        "sbc_grupos_smt": len(sbc_groups),
        "sbc_threads_por_grupo": threads_per_core,
        "gerador_cpus": list(GENERATOR_CPUS),
        "gerador_grupos_smt": len(generator_groups),
        "pares_smt_guest": [sorted(siblings[cpu]) for cpu in range(0, 32, 2)],
    }
    return sbc_taskset, generator_taskset, proof


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    args = parser.parse_args()
    try:
        sbc, generator, proof = select(args.profile, CPUSET.read_text())
    except (OSError, ValueError) as error:
        parser.exit(2, f"FAIL_RESOURCE_LIMIT {error}\n")
    with Path("affinity-topology.json").open("x", encoding="utf-8") as output:
        json.dump(proof, output, indent=2, ensure_ascii=False)
        output.write("\n")
    with Path("siblings.txt").open("x", encoding="utf-8") as output:
        for cpu in proof["sbc_cpus"] + proof["gerador_cpus"]:
            pair = proof["pares_smt_guest"][cpu // 2]
            output.write(f"{pair[0]}-{pair[1]}\n")
    print(generator, sbc)


if __name__ == "__main__":
    main()
