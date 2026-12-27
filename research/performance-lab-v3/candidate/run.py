#!/usr/bin/env python3
"""Execute a candidata SBC em um laboratório Linux com loopback isolado."""

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
GENERATOR = REPO / "benchmarks/capacity-cps10/generator/experiment.py"
sys.path.insert(0, str(GENERATOR.parent))
from scenarios import MODES
from experiment import P4_MODES, rtp_sample_offsets

RC2_SHA256 = {
    "reference": "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d",
    "optimized": "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b",
}


def cpus(text):
    values = tuple(int(item) for item in text.split(","))
    if not values or min(values) < 0 or len(values) != len(set(values)):
        raise argparse.ArgumentTypeError("informe CPUs lógicas distintas e não negativas")
    return values


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2, default=str)
        stream.write("\n")


@contextmanager
def preserve_scratch_on_error():
    path = Path(tempfile.mkdtemp(prefix="luminor-candidate.", dir="/dev/shm"))
    try:
        yield path
    except BaseException:
        print(f"Área temporária preservada: {path}", file=sys.stderr)
        raise
    else:
        shutil.rmtree(path)


def validate(args):
    bounds = (args.caps, args.window, args.settle)
    if not all(math.isfinite(value) for value in bounds) or min(bounds) <= 0 or args.calls <= 0:
        raise ValueError("chamadas, CAPS e durações devem ser positivos e finitos")
    rtp_sample_offsets(args.window, 1.2, 3)
    allocation = [*args.sbc_cpus, *args.gen_cpus, args.capture_cpu]
    if len(set(allocation)) != len(allocation):
        raise ValueError("SBC, gerador e captura precisam de CPUs lógicas distintas")
    if not set(allocation) <= os.sched_getaffinity(0):
        raise ValueError("CPU solicitada fora do cpuset efetivo do executor")
    if args.instances is not None:
        if (args.mode not in P4_MODES or args.pollers is not None or args.poller_size is not None
                or args.poller_per_thread or args.batch_evidence or args.shards is not None):
            raise ValueError("a topologia P4 exige encaminhamento sem transcodificação e fixa workers, shards e pollers")
        if (len(args.sbc_cpus) not in (4, 8) or len(args.sbc_cpus) % args.instances
                or args.calls % len(args.sbc_cpus)):
            raise ValueError("P4 exige 4 ou 8 CPUs do SBC e concorrência divisível pelo número de CPUs")
    if args.pollers is not None and args.pollers <= 0:
        raise ValueError("informe uma quantidade positiva de pollers")
    if args.shards is not None and args.shards <= 0:
        raise ValueError("informe uma quantidade positiva de shards")
    rc2 = MODES[args.mode]["rc2_engine"]
    if bool(rc2) != bool(args.rc2_lib):
        raise ValueError("informe a biblioteca privada da variante somente para Standard ou Luminor")
    if bool(rc2 or args.mode == "passthrough_g729") != bool(args.g729_lib):
        raise ValueError("G.729 exige uma biblioteca explícita para gerar a fixture")
    if rc2 and digest(args.rc2_lib) != RC2_SHA256[rc2]:
        raise ValueError(f"biblioteca diferente da variante RC.2 {rc2} qualificada")
    if args.g729_lib and digest(args.g729_lib) != RC2_SHA256["reference"]:
        raise ValueError("use a mesma biblioteca Reference para gerar as fixtures G.729")
    if args.batch_evidence and args.mode != "bridge":
        raise ValueError("recepção em lote está habilitada apenas no Bridge experimental")
    if args.batch_evidence:
        evidence = json.loads(args.batch_evidence.read_bytes())
        profile = {key: getattr(args, key) for key in ("mode", "calls", "caps", "window", "shards")}
        if evidence.get("profile") != profile:
            raise ValueError("a evidência de rajadas deve identificar o perfil exato solicitado")
        adjacent = evidence.get("cadence", {}).get("same_socket_under_or_equal_1ms", {}).get("adjacent_pcma_frames")
        if type(adjacent) is not int or adjacent <= 0:
            raise ValueError("o lote exige evidência de quadros PCMA adjacentes até 1 ms na mesma tupla")


def csv(values):
    return ",".join(map(str, values))


def generator_arguments(args):
    options = [
        "--runtime", args.runtime, "--compile-trunks", REPO / "engines/opensips/compile-trunks.py",
        "--sipp", args.sipp, "--machine", args.machine, "--mode", args.mode,
        "--run-id", args.out.name, "--calls", args.calls, "--caps", args.caps, "--window", args.window,
        "--settle", args.settle, "--sbc-cpus", csv(args.sbc_cpus), "--gen-cpus", csv(args.gen_cpus),
        "--tcpdump-cpu", args.capture_cpu, "--sipp-no-stdin", "--capture", "sip", "--keep-full-pcap",
        "--rtp-capture", "sample", "--rtp-sample-seconds", "1.2", "--rtp-sample-count", "3",
        "--strict-measurement", "--exploration",
    ]
    if args.instances is None:
        options.extend(["--rtpengine-threads", args.pollers or len(args.sbc_cpus)])
    for key in ("shards", "sipp_lib_dir", "rc2_lib", "g729_lib", "poller_size", "instances"):
        flag = {"instances": "--p4-instances", "poller_size": "--rtpengine-poller-size"}.get(
            key, "--" + key.replace("_", "-"))
        if (value := getattr(args, key)) is not None:
            options.extend([flag, value])
    if args.poller_per_thread:
        options.append("--rtpengine-poller-per-thread")
    if args.batch_evidence:
        options.append("--rtpengine-p6-recv-batch")
    return list(map(str, options))


def competitors(own=None):
    rows = {}
    for line in subprocess.check_output(["ps", "--cols", "160", "-eo", "pid=,ppid=,stat=,comm="], text=True).splitlines():
        pid, parent, state, command = line.split(None, 3)
        rows[int(pid)] = int(parent), state, command
    excluded = {own}
    while True:
        descendants = {pid for pid, (parent, _, _) in rows.items() if parent in excluded}
        if descendants <= excluded:
            break
        excluded.update(descendants)
    return {pid: command for pid, (_, state, command) in rows.items() if pid not in excluded and not state.startswith("Z")
            and (command.startswith("qemu-system-") or command in {"sipp", "opensips", "rtpengine", "apt-get", "dpkg"})}


def runtime_manifest(runtime):
    manifest = runtime / "SHA256SUMS"
    names = set()
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(r"[0-9a-f]{64} [ *](.+)", line)
        if not match:
            raise ValueError("linha inválida no SHA256SUMS do runtime")
        path = Path(match[1])
        if (path.is_absolute() or ".." in path.parts or path in names
                or not (runtime / path).resolve().is_relative_to(runtime)):
            raise ValueError("caminho externo ou duplicado no SHA256SUMS do runtime")
        names.add(path)
    required = {Path("bin/rtpengine"), Path("bin/opensips")}
    for directory in ("lib", "modules"):
        required.update(path.relative_to(runtime) for path in (runtime / directory).rglob("*") if path.is_file())
    if not required <= names:
        raise ValueError("binário, módulo ou biblioteca do runtime ausente do SHA256SUMS")
    subprocess.run(["sha256sum", "--quiet", "--strict", "--check", manifest.name], cwd=runtime, check=True)
    return manifest


def run(args):
    validate(args)
    if os.name != "posix" or not Path("/proc/sys/kernel/osrelease").exists():
        raise ValueError("execute a candidata num host Linux de laboratório")
    args.sipp = args.sipp.resolve(strict=True)
    if not args.sipp.is_file() or not os.access(args.sipp, os.X_OK):
        raise ValueError("SIPp indisponível ou sem permissão de execução")
    args.out.mkdir(mode=0o700)
    with Path("/dev/shm/luminor-epoll-abba.lock").open("a") as reservation:
        fcntl.flock(reservation, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if active := competitors():
            write(args.out / "preflight.json", active)
            raise ValueError("bancada ocupada no pré-teste")
        inputs = [runtime_manifest(args.runtime), args.sipp, HERE / "run.py", HERE / "isolated.sh",
                  *sorted(GENERATOR.parent.glob("*.py")),
                  *sorted((REPO / "engines/opensips").glob("*.py")), REPO / "engines/opensips/templates/p0.cfg"]
        if args.instances is not None:
            inputs.extend(HERE.parent / path for path in (
                "multi-instance/bridge_capture.py", "multi-instance/bridge_config.py",
                "multi-instance/capacity_config.py", "multi-instance/capacity_media.py",
                "multi-instance/capacity_wire.py", "multi-instance/plan.py", "multi-instance/run_bridge.py",
                "opensips/audit_ng_drain.py", "opensips/audit_sip_ng_teardown.py",
                "regression-tests/audit_pcma_payload.py",
            ))
        inputs.extend(item for item in (args.rc2_lib, args.g729_lib, args.batch_evidence) if item)
        if args.sipp_lib_dir:
            inputs.extend(sorted(path for path in args.sipp_lib_dir.rglob("*") if path.is_file()))
        topology = {str(cpu): Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text().strip()
                    for cpu in (*args.sbc_cpus, *args.gen_cpus, args.capture_cpu)}
        groups = [{topology[str(cpu)] for cpu in group}
                  for group in (args.sbc_cpus, args.gen_cpus, (args.capture_cpu,))]
        if sum(map(len, groups)) != len(set().union(*groups)):
            raise ValueError("SBC, gerador e captura compartilham irmãos SMT")
        resources = {"nofile": resource.getrlimit(resource.RLIMIT_NOFILE),
                     "scratch_free_bytes": shutil.disk_usage("/dev/shm").free,
                     "output_free_bytes": shutil.disk_usage(args.out).free,
                     "cgroup": Path("/proc/self/cgroup").read_text(),
                     "meminfo": Path("/proc/meminfo").read_text()}
        cgroup_v2 = next((entry[3:] for entry in resources["cgroup"].splitlines() if entry.startswith("0::")), None)
        if cgroup_v2 is not None:
            root = Path("/sys/fs/cgroup") / cgroup_v2.lstrip("/")
            for name in ("cpu.max", "cpuset.cpus.effective", "memory.max", "pids.max"):
                path = root / name
                if path.exists():
                    resources[name] = path.read_text().strip()
        if args.calls >= 100 and min(resources["scratch_free_bytes"], resources["output_free_bytes"]) < 419430400:
            raise ValueError("espaço abaixo do mesmo mínimo de 400 MiB da campanha local")
        with preserve_scratch_on_error() as scratch:
            raw = scratch / "bridge"
            command = [
                "timeout", "--kill-after=15", str(math.ceil(90 + 2 * args.calls / args.caps + 2 * args.window + 2 * args.settle)),
                "unshare", "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
                "bash", str(HERE / "isolated.sh"), os.readlink("/proc/self/ns/net"), str(args.capture_cpu),
                str(GENERATOR), *generator_arguments(args), "--out", str(raw),
            ]
            write(args.out / "candidate.json", {"options": vars(args), "kernel": os.uname().release,
                  "cpus_allowed": sorted(os.sched_getaffinity(0)), "thread_siblings": topology,
                  "source_commit": subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
                  if shutil.which("git") else None, "argv": command, "resources": resources,
                  "path_under_test": "userspace",
                  "inputs_sha256": {str(item): digest(item) for item in inputs}})
            shutil.copyfile(inputs[0], args.out / "runtime.sha256")
            env = {key: value for key, value in os.environ.items() if not key.startswith(("LD_", "LUMINOR_", "PYTHON"))}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            samples, shared = 0, False
            with (args.out / "launcher.log").open("x") as log, (args.out / "occupancy.jsonl").open("x") as occupancy:
                child = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
                try:
                    while True:
                        outside = competitors(child.pid)
                        occupancy.write(json.dumps({"epoch": time.time(), "outside": outside}) + "\n")
                        occupancy.flush()
                        samples += 1
                        shared |= bool(outside)
                        try:
                            rc = child.wait(timeout=1)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if child.poll() is None:
                        child.terminate()
                        child.wait()
                    if raw.is_dir():
                        shutil.copytree(raw, args.out / "bridge")
            if rc == 0 and args.rc2_lib:
                result = json.loads((args.out / "bridge/result.json").read_bytes())
                loaded = result["rtpengine_topology"]["loaded_libraries"]
                if str(args.rc2_lib) not in loaded:
                    raise ValueError("biblioteca RC.2 solicitada não aparece nos mapas do RTPengine")
            write(args.out / "execution.json", {"exit_code": rc, "occupancy_samples": samples,
                  "bench_shared": shared, "scope": "exploratory_local_loopback",
                  "scratch_origin": str(scratch)})
            return 3 if shared and rc == 0 else rc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=lambda p: Path(p).resolve(strict=True))
    parser.add_argument("--out", required=True, type=lambda p: Path(p).resolve())
    parser.add_argument("--machine", default="ryzen-local-candidate")
    parser.add_argument("--mode", choices=MODES, default="bridge")
    parser.add_argument("--calls", type=int, default=16)
    parser.add_argument("--caps", type=float, default=4)
    parser.add_argument("--window", type=float, default=30)
    parser.add_argument("--settle", type=float, default=2)
    parser.add_argument("--sbc-cpus", type=cpus, required=True)
    parser.add_argument("--gen-cpus", type=cpus, required=True)
    parser.add_argument("--capture-cpu", type=int, required=True)
    parser.add_argument("--pollers", type=int)
    parser.add_argument("--poller-size", type=int, choices=(16, 32, 64, 128, 256))
    parser.add_argument("--poller-per-thread", action="store_true")
    parser.add_argument("--instances", choices=(1, 2, 4, 8), type=int)
    parser.add_argument("--shards", type=int)
    parser.add_argument("--sipp", type=Path, default=Path("/usr/bin/sipp"))
    for flag in ("sipp-lib-dir", "rc2-lib", "g729-lib", "batch-evidence"):
        parser.add_argument("--" + flag, type=lambda p: Path(p).resolve(strict=True))
    args = parser.parse_args()
    try:
        return run(args)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
