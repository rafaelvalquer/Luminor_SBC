"""Concilia a geração instalada na VM com o perfil nativo G.729 c1640."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path, expected):
    require(digest(path) == expected, f"SHA-256 divergente: {path.name}")
    return json.loads(path.read_bytes())


def compare_launch(package, vm_media, native_report, launch_profile):
    # Execute apenas os construtores argv do payload já validado por SHA-256.
    with tempfile.TemporaryDirectory(prefix="luminor-rc1-argv-") as temp:
        subprocess.run(["dpkg-deb", "-x", str(package), temp], check=True)
        root = Path(temp)
        module_path = (root / "usr/lib/luminor-rc1-lab/repo/research"
                       / "performance-lab-v3/multi-instance")
        units = root / "usr/lib/systemd/system"
        for name, role in (("sip", "sip"), ("media@", "media %i")):
            unit = units / f"luminor-rc1-lab-{name}.service"
            command = next(line for line in unit.read_text().splitlines()
                           if line.startswith("ExecStart="))
            controller = "/" + str(module_path.relative_to(root) / "rc1_systemd.py")
            require(command == f"ExecStart=/usr/bin/python3 -B {controller} launch {role}",
                    f"Unidade {name} usa outro launcher")
        command = """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from rc1_systemd import media_argv, sip_argv
rows = json.load(sys.stdin)
args = (rows,) if sys.argv[2] == "c1640" else ()
print(json.dumps({"sip": sip_argv(Path("/fixture"), *args), "media": {
    str(row["ng_port"]): media_argv(row, *args) for row in rows}}))
"""
        planned = json.loads(subprocess.check_output(
            [sys.executable, "-IB", "-c", command, str(module_path), launch_profile],
            input=json.dumps(vm_media["daemons"]), text=True))
    native_media = native_report["p4"]
    by_instance = {}
    for port, fixture in planned["media"].items():
        startup = native_media["startup"][port]["argv"]
        sustained = native_media["sustained"][port]["argv"]
        require(startup == sustained, f"Argumentos nativos mudaram na instância {port}")
        require(Path(fixture[0]).name == Path(startup[0]).name,
                f"Nome de executável divergente na instância {port}")
        # Caminhos absolutos já são comparados por hash na auditoria de componentes.
        native_args = Counter(startup[1:])
        fixture_args = Counter(fixture[1:])
        by_instance[port] = {
            "native_only": sorted((native_args - fixture_args).elements()),
            "package_only": sorted((fixture_args - native_args).elements()),
        }
    sip = planned["sip"]
    shm = {"native_mib": native_report["parameters"]["opensips_shm_mib"],
           "package_mib": int(sip[sip.index("-m") + 1])}
    return {
        "opensips_shm": shm,
        "rtpengine_argument_differences": by_instance,
        "compared_rtpengine_arguments_and_shm_match": (
            shm["native_mib"] == shm["package_mib"]
            and all(not diff["native_only"] and not diff["package_only"]
                    for diff in by_instance.values())
        ),
    }


def audit(native, vm, package, state, check_launch=False, aligned=False):
    sustained = state["rc1_g729_sustained_10min"]
    if aligned:
        transition = state["rc1_debian_c1640_aligned_transition"]
        package_sha = transition["package_sha256"]
        launch_profile = "c1640"
    else:
        transition = state["rc1_debian_c1640_transition_rerun"]
        package_sha = state["rc1_debian_g729_c1640_opt_in"]["package_sha256"]
        launch_profile = "historical"
    require(digest(package) == package_sha, "Pacote Debian divergente")
    require(digest(vm / "inputs.sha256") == transition["inputs_manifest_sha256"],
            "Manifesto de entrada da VM divergente")
    require(any(row.split()[0] == package_sha and row.endswith("/rc1-lab.deb")
                for row in (vm / "inputs.sha256").read_text().splitlines()),
            "Pacote ausente do manifesto de entrada da VM")
    proof = vm / "proof"
    require(digest(proof / "package-result.txt") == transition["package_result_sha256"],
            "Prova da instalação divergente")
    queue = load(proof / "queue-result.json", transition["queue_proof_sha256"])
    require(queue["status"] == "PASS" and queue["runtime_completion"] == "systemd",
            "Fila systemd não aprovada")
    generation = queue["generations"]["4"]
    require(len(generation) == 64 and all(c in "0123456789abcdef" for c in generation),
            "Identificador da geração inválido")
    selected = proof / "generations-proof/generations" / generation
    descriptor = load(selected / "generation.json", generation)
    vm_seal = load(selected / "rc1-revision.json", descriptor["rc1-revision.json"])
    require(digest(selected / "opensips.cfg") == descriptor["opensips.cfg"],
            "OpenSIPS efetivo da VM divergente")

    bridge = native / "bridge"
    report_sha = sustained["hashes"]["bridge/result.json"]
    report = load(bridge / "result.json", report_sha)
    require(report["classification"] == "PASS", "Rodada nativa não aprovada")
    native_seal_sha = report["p4"]["rc1_revision_sha256"]
    native_seal = load(bridge / "rc1-revision.json", native_seal_sha)
    require(vm_seal["inputs_sha256"] == native_seal["inputs_sha256"],
            "Insumos de mídia e sinalização divergentes")
    require(vm_seal["admission"] == native_seal["admission"], "Admissão divergente")
    native_media = native_seal["media"]
    vm_media = vm_seal["media"]
    require(native_media["capacity_calls"] == 1640 and native_media["cdr_nice"] == 5,
            "Perfil fora do c1640 esperado")
    require(native_media.keys() == vm_media.keys(), "Campos de mídia divergentes")
    for key in native_media.keys() - {"daemons"}:
        require(native_media[key] == vm_media[key], f"Perfil de mídia divergente: {key}")
    require(len(native_media["daemons"]) == len(vm_media["daemons"]) == 4,
            "Número de instâncias divergente")
    for live, guest in zip(native_media["daemons"], vm_media["daemons"], strict=True):
        require({k: v for k, v in live.items() if k != "cpus"}
                == {k: v for k, v in guest.items() if k != "cpus"},
                "Mapeamento de instância ou pool divergente")
        require(len(live["cpus"]) == len(guest["cpus"]) == 1, "Afinidade fora de 4×1")
        runtime = report["p4"]["loaded_runtime"][str(live["ng_port"])]
        require(runtime["executable_sha256"] == native_seal["inputs_sha256"]["rtpengine"]
                and "/runtime/lib/libbcg729.so.0" in runtime["loaded_libraries"],
                "Runtime nativo diverge do selo")
    priority = queue["runtime_evidence"]["cdr_spool"]["priority"]["candidate"]
    cdr_sha = report["p4_full_services"]["component_sha256"]["/bin-lab/cdr-spool"]
    require(cdr_sha == priority["identity"]["sha256"] == descriptor["cdr-spool"]
            and priority["nice"] == 5 and report["p4_full_services"]["cdr_nice"] == 5,
            "Spool CDR divergente")
    result = {
        "status": "PASS_COMPONENT_BINDING",
        "package_sha256": package_sha,
        "native_result_sha256": report_sha,
        "native_seal_sha256": native_seal_sha,
        "vm_generation": generation,
        "vm_seal_sha256": descriptor["rc1-revision.json"],
        "shared_sealed_inputs": native_seal["inputs_sha256"],
        "shared_cdr_spool_sha256": cdr_sha,
        "shared_admission": True,
        "shared_trunk_sets": True,
        "shared_pools": [[d["port_min"], d["port_max"]] for d in native_media["daemons"]],
        "same_affinity_ids": [d["cpus"] for d in native_media["daemons"]]
        == [d["cpus"] for d in vm_media["daemons"]],
        "same_profile_sha256": native_seal["profile_sha256"] == vm_seal["profile_sha256"],
        "same_rendered_opensips_sha256": native_seal["opensips_sha256"]
        == vm_seal["opensips_sha256"],
        "capacity_eligible": False,
    }
    if check_launch:
        result["launch_comparison"] = compare_launch(package, vm_media, report, launch_profile)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("native", "vm", "package", "state"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--check-launch", action="store_true")
    parser.add_argument("--require-launch-parity", action="store_true",
                        help="retorna 2 se a SHM ou os argumentos do RTPengine divergirem")
    parser.add_argument("--aligned-package", action="store_true",
                        help="usa os hashes publicados para o pacote com os argumentos alinhados")
    args = parser.parse_args()
    try:
        report = audit(args.native, args.vm, args.package, json.loads(args.state.read_bytes()),
                       check_launch=args.check_launch or args.require_launch_parity,
                       aligned=args.aligned_package)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Auditoria recusada: {error}\n")
    print(json.dumps(report, indent=2))
    if (args.require_launch_parity
            and not report["launch_comparison"]["compared_rtpengine_arguments_and_shm_match"]):
        parser.exit(2, "Preflight de paridade de lançamento recusado\n")


if __name__ == "__main__":
    main()
