"""Stage sealed generations and runtime for the isolated systemd VM."""
import argparse
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
LAB = REPO / "research/performance-lab-v3/multi-instance"
sys.path[:0] = [str(REPO / "benchmarks/capacity-cps10/generator"), str(LAB)]

from bridge_config import CDR_MODULES
from rc1_admission import CFGUTILS
from rc1_revision import digest_bytes, seal_revision, verify_effective_config


def copy_bundle(stage, runtime, module, library):
    stage.mkdir(mode=0o755)
    shutil.copytree(runtime, stage / "runtime", symlinks=True)
    shutil.copyfile(module, stage / "runtime/mi_datagram.so")
    shutil.copyfile(library, stage / "runtime/lab-bcg729.so")
    for relative in ("benchmarks/capacity-cps10/generator", "research/performance-lab-v3/multi-instance"):
        shutil.copytree(REPO / relative, stage / "repo" / relative, ignore=shutil.ignore_patterns("__pycache__"))
    lab = stage / "repo/lab"
    lab.mkdir()
    for name in ("check-p2-deferred-reinvite-sip.py", "opensips_statistics.py", "rtpengine_ng.py", "sip_cancel.py"):
        shutil.copyfile(REPO / "lab" / name, lab / name)
    for name in ("exercise.sh", "exercise.py", "luminor-rc1-lab-sip.service", "luminor-rc1-lab-media@.service"):
        shutil.copyfile(HERE / name, stage / name)


def write_generations(stage, bridge, cfgutils, *, cdr_spool=None, expand_g729=False, cpus=(0, 1, 2, 3)):
    original = json.loads((bridge / "result.json").read_bytes())
    inputs = original["hashes_inputs"]
    for name in ("opensips", "rtpengine"):
        assert digest_bytes((stage / "runtime/bin" / name).read_bytes()) == inputs[name]
    assert digest_bytes((stage / "runtime/lab-bcg729.so").read_bytes()) == inputs["g729_encoder_lib"]
    profile = (bridge / "profile.json").read_bytes()
    base = (bridge / "opensips.base.cfg").read_bytes()
    old_mpath = b'mpath="/runtime/modules/"'
    if base.count(old_mpath) != 1:
        raise ValueError("mpath original não corresponde ao canário nativo")
    base = base.replace(old_mpath, b'mpath="/opt/luminor-rc1/runtime/modules/"', 1)
    enable_cdr = runpy.run_path(str(REPO / "engines/opensips/compile-trunks.py"))["enable_cdr_events"]
    if expand_g729 and not cdr_spool:
        raise ValueError("o perfil expandido exige o spool CDR da fixture")
    selected = {}
    evi_socket = "/run/luminor-rc1-cdr-evi/events.sock" if cdr_spool else "/proof/cdr/events.sock"
    for instances in (1, 4):
        capacity = 1640 if expand_g729 and instances == 4 else 1500
        artifact, manifest = seal_revision(
            profile, base, list(cpus), inputs, cdr_nice=5 if cdr_spool else 0, media_instances=instances,
            admission_cfgutils_sha256=digest_bytes(cfgutils.read_bytes()), capacity_calls=capacity
        )
        rendered = enable_cdr(
            artifact.decode(), evi_socket, "rc1-systemd-lab",
            f"{instances:032x}", journal="/proof/cdr/calls.log"
        )
        for module in CDR_MODULES:
            old = f'loadmodule "{module}.so"'
            if rendered.count(old) != 1:
                raise ValueError(f"declaração de módulo inesperada: {module}")
            rendered = rendered.replace(old, f'loadmodule "/usr/lib/x86_64-linux-gnu/opensips/modules/{module}.so"', 1)
        anchor = f'loadmodule "{CFGUTILS}"\n'
        effective = rendered.replace(
            anchor, anchor + 'loadmodule "/opt/luminor-rc1/runtime/mi_datagram.so"\n'
            'modparam("mi_datagram", "socket_name", "/run/luminor-rc1-lab-sip/server.sock")\n'
            'modparam("mi_datagram", "unix_socket_mode", 0600)\n', 1
        ).encode()
        verify_effective_config(artifact, effective)
        files = {"opensips.cfg": effective, "opensips.rc1.cfg": artifact, "rc1-revision.json": manifest}
        descriptor = {name: digest_bytes(data) for name, data in files.items()}
        descriptor["mi_datagram.so"] = digest_bytes((stage / "runtime/mi_datagram.so").read_bytes())
        if capacity == 1640:
            descriptor["cdr-spool"] = digest_bytes(cdr_spool.read_bytes())
        receipt = (json.dumps(descriptor, sort_keys=True) + "\n").encode()
        generation = digest_bytes(receipt)
        directory = stage / "generations" / generation
        directory.mkdir(parents=True)
        for name, data in {**files, "generation.json": receipt}.items():
            (directory / name).write_bytes(data)
        selected[str(instances)] = generation
    (stage / "revisions.json").write_text(json.dumps(selected, sort_keys=True) + "\n")
    print(json.dumps(selected, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for parameter in ("stage", "runtime", "mi_module", "g729_library", "bridge", "cfgutils"):
        parser.add_argument(parameter, type=Path)
    parser.add_argument("--admin-binaries", type=Path)
    parser.add_argument("--lab-deb", type=Path)
    parser.add_argument("--cdr-spool", type=Path, help="binário CDR verificado da bancada")
    parser.add_argument("--sipp", type=Path, help="SIPp fixado da referência G.729 para o canário nativo")
    parser.add_argument("--c1640-reference", type=Path, help="resultado selado para preparar somente os UAS c1640")
    parser.add_argument("--wire-canary", action="store_true", help="qualifica o gravador no canário SIPp c4")
    parser.add_argument("--clock-canary", action="store_true", help="acopla o coletor monotônico ao gravador")
    parser.add_argument("--load-c1640", action="store_true", help="arma a campanha c1640 com observação obrigatória")
    parser.add_argument("--expand-g729", action="store_true", help="habilita só o perfil G.729 4×1 selado c1640")
    args = parser.parse_args()
    if (args.lab_deb is not None or args.cdr_spool is not None) and args.admin_binaries is None:
        parser.error("--lab-deb e --cdr-spool exigem --admin-binaries")
    if args.expand_g729 and (args.lab_deb is None or args.cdr_spool is None):
        parser.error("--expand-g729 exige --lab-deb e --cdr-spool")
    native = args.lab_deb is not None and subprocess.check_output(
        ["dpkg-deb", "-f", str(args.lab_deb), "Package"], text=True
    ).strip() == "luminor-sbc-rc1-native-lab"
    if native and not args.expand_g729:
        parser.error("o pacote nativo exige --expand-g729")
    if args.sipp is not None and not native:
        parser.error("--sipp exige o pacote nativo")
    if args.c1640_reference is not None and (args.sipp is None or not args.c1640_reference.is_file()):
        parser.error("--c1640-reference exige um resultado regular e --sipp")
    if args.wire_canary and (args.sipp is None or (args.c1640_reference is not None and not args.load_c1640)):
        parser.error("--wire-canary exige o canário SIPp c4")
    if args.clock_canary and not args.wire_canary:
        parser.error("--clock-canary exige --wire-canary")
    if args.load_c1640 and (not args.clock_canary or args.c1640_reference is None):
        parser.error("--load-c1640 exige captura contínua, relógio e referência selada")
    os.umask(0o022)
    copy_bundle(args.stage, args.runtime, args.mi_module, args.g729_library)
    if args.admin_binaries is None:
        write_generations(args.stage, args.bridge, args.cfgutils)
        return
    bin_dir = args.stage / "bin"
    bin_dir.mkdir()
    for name in ("management-api", "node-agent", "admin-bootstrap", "queue-test", "config-deploy"):
        shutil.copy2(args.admin_binaries / name, bin_dir / name)
    if args.cdr_spool is not None:
        if not args.cdr_spool.is_file() or not os.access(args.cdr_spool, os.X_OK):
            raise ValueError("binário CDR da bancada inexistente ou sem permissão de execução")
        target = bin_dir / "cdr-spool"
        shutil.copy2(args.cdr_spool, target)
        target.chmod(0o755)
        (args.stage / "cdr-spool.sha256").write_text(f"{digest_bytes(target.read_bytes())}  bin/cdr-spool\n")
    for relative in ("engines/opensips", "database/migrations"):
        shutil.copytree(REPO / relative, args.stage / "repo" / relative, ignore=shutil.ignore_patterns("__pycache__"))
    installer = args.stage / "repo/installer"
    installer.mkdir()
    shutil.copy2(REPO / "installer/opensips-runtime.sh", installer)
    candidate = args.stage / "repo/research/performance-lab-v3/candidate"
    shutil.copytree(HERE, candidate / "systemd", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("verify-rc1-admin-queue.sh", "verify-rc1-admin-queue.py"):
        shutil.copy2(HERE.parent / name, candidate)
    shutil.copy2(args.bridge / "profile.json", args.stage / "profile-input.json")
    if args.lab_deb is not None:
        archive = args.stage / "rc1-lab.deb"
        shutil.copyfile(args.lab_deb, archive)
        (args.stage / "rc1-lab.deb.sha256").write_text(f"{digest_bytes(archive.read_bytes())}  {archive.name}\n")
        (args.stage / "repo/research/performance-lab-v3/multi-instance/rc1_systemd.py").unlink()
    if args.expand_g729:
        (args.stage / "rc1-c1640").touch()
    (args.stage / "admin-fixture").touch()
    if native:
        data = subprocess.check_output(["dpkg-deb", "--fsys-tarfile", str(archive)])
        guard = "./usr/lib/luminor-rc1-lab/repo/research/performance-lab-v3/multi-instance/rc1_native_admission.py"
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as payload:
            member = payload.getmember(guard)
            if not member.isfile():
                raise ValueError("guarda nativa ausente do payload regular")
            with payload.extractfile(member) as stream:
                guard_bytes = stream.read()
        expected_guard = (LAB / "rc1_native_admission.py").read_bytes()
        if guard_bytes.replace(b"\r\n", b"\n") != expected_guard.replace(b"\r\n", b"\n"):
            raise ValueError("guarda do pacote nativo diverge da revisão da fixture")
        (args.stage / "native-admission.py").write_bytes(guard_bytes)
        members = [
            "rc1-lab.deb", "native-admission.py", "exercise.sh", "exercise.py", "rc1-c1640",
            "bin/cdr-spool", "profile-input.json",
            "repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.py",
            "repo/research/performance-lab-v3/candidate/verify-rc1-admin-queue.sh",
            "repo/research/performance-lab-v3/candidate/systemd/prepare-fixture.py",
        ]
        if args.sipp is not None:
            shutil.copy2(args.sipp, bin_dir / "sipp")
            (bin_dir / "sipp").chmod(0o755)
            members.extend(("bin/sipp", "repo/research/performance-lab-v3/candidate/systemd/native_sipp_canary.py"))
            members.append("repo/research/performance-lab-v3/candidate/systemd/native_observation.py")
        if args.c1640_reference is not None:
            shutil.copyfile(args.c1640_reference, args.stage / "native-c1640-reference.json")
            members.extend(("native-c1640-reference.json",
                            "repo/research/performance-lab-v3/candidate/systemd/native_sipp_c1640.py"))
        if args.load_c1640:
            (args.stage / "native-load-c1640").touch()
            members.append("native-load-c1640")
        if args.wire_canary:
            (args.stage / "native-wire-canary").touch()
            members.append("native-wire-canary")
            network = "research/performance-lab-v3/network"
            (args.stage / "repo" / network).mkdir()
            for name in ("audit_ng_rtp_counters.py", "analyze_ng_capture.py", "snapshot_network.py"):
                member = f"repo/{network}/{name}"
                shutil.copyfile(REPO / network / name, args.stage / member)
                members.append(member)
            for name in ("docker-run.py", "docker_clock.py"):
                shutil.copyfile(HERE.parent / name, candidate / name)
                members.append(f"repo/research/performance-lab-v3/candidate/{name}")
            members.append("repo/research/performance-lab-v3/candidate/systemd/native_wire_canary.py")
        if args.clock_canary:
            (args.stage / "native-clock-canary").touch()
            members.append("native-clock-canary")
            clock = "research/performance-lab-v3/capacity/monotonic"
            (args.stage / "repo" / clock).mkdir(parents=True)
            for name in ("canary.py", "protocol_canary.py", "socket_probe.c"):
                member = f"repo/{clock}/{name}"
                shutil.copyfile(REPO / clock / name, args.stage / member)
                members.append(member)
        (args.stage / "fixture-qualification.sha256").write_text("".join(
            f"{digest_bytes((args.stage / name).read_bytes())}  {name}\n" for name in members
        ))


if __name__ == "__main__":
    main()
