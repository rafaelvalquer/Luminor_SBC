#!/usr/bin/env python3
"""Canário Bridge PCMA e PCMA ↔ G.729 concorrentes em um namespace WSL."""

import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

from run import (
    HERE, REPO, RC2_SHA256, competitors, cpus, csv, digest, preserve_scratch_on_error,
    runtime_manifest, write,
)

LAB = REPO / "lab"
COMPILER = REPO / "engines/opensips/compile-trunks.py"
TEMPLATE = COMPILER.parent / "templates/p1-trunks.example.json"
SBC = "192.168.57.20"
PEERS = ("192.168.57.10", "192.168.57.11", "192.168.57.30", "192.168.57.31")
PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
SCRIPT = Path(__file__).resolve()


def configure_network(parent_net, parent_user):
    if (os.getpid() != 1 or parent_net == os.readlink("/proc/self/ns/net")
            or parent_user == os.readlink("/proc/self/ns/user")):
        raise ValueError("o canário exige PID 1 e namespaces privados de rede e usuário")
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"]))
    if {link["ifname"] for link in links} != {"lo"}:
        raise ValueError("o canário exige um namespace com somente loopback")
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"]).strip():
            raise ValueError("rota padrão presente no namespace")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for address in (SBC, *PEERS):
        subprocess.run(["ip", "addr", "add", f"{address}/32", "dev", "lo"], check=True)


def render(out, runtime, env):
    profile = json.loads(TEMPLATE.read_text(encoding="utf-8").replace("192.168.56.", "192.168.57."))
    profile["trunks"].append({"id": "pbx_transcode", "direction": "inbound", "address": PEERS[1], "port": 5060})
    profile["routes"][1]["inbound"] = "pbx_transcode"
    raw = out / "opensips.raw.cfg"
    write(out / "trunks.json", profile)
    subprocess.run([sys.executable, "-B", COMPILER, out / "trunks.json", "--out", raw], check=True)
    config = raw.read_text(encoding="utf-8")
    marker = '    $rtp_relay_peer = "replace-origin replace-session-connection";'
    if config.count(marker) != 1:
        raise ValueError("inicialização comum de mídia ausente ou ambígua")
    overlay = (
        '    if ($rU == "7001") {\n'
        '        $rtp_relay = "replace-origin replace-session-connection codec-mask-PCMA codec-transcode-G729";\n'
        '    }\n'
    )
    compiled = out / "opensips.cfg"
    compiled.write_text(f'mpath="{runtime / "modules"}/"\n' + config.replace(marker, overlay + marker),
                        encoding="utf-8")
    with (out / "opensips-check.log").open("x") as log:
        subprocess.run([runtime / "bin/opensips", "-C", "-f", compiled],
                       env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=20)
    return compiled


def wrapper(directory, name, affinity, command, *options):
    path = directory / name
    path.write_text("#!/bin/sh\nexec " + shlex.join(["taskset", "-c", affinity, str(command), *options])
                    + ' "$@"\n', encoding="utf-8")
    path.chmod(0o700)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def wait_ready(process, predicate, label):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{label} terminou com código {process.returncode}")
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError(f"{label} não ficou pronto")


def process_info(pid):
    root = Path("/proc") / str(pid)
    mappings = set()
    for line in (root / "maps").read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and fields[5].startswith("/") and ".so" in fields[5]:
            mappings.add(fields[5])
    threads = {
        task.name: {"name": (task / "comm").read_text().strip(),
                    "cpus": sorted(os.sched_getaffinity(int(task.name)))}
        for task in (root / "task").iterdir()
    }
    return {"pid": pid, "argv": (root / "cmdline").read_bytes().decode().rstrip("\0").split("\0"),
            "exe_sha256": digest(root / "exe"), "libraries": sorted(mappings), "threads": threads}


def verified_codecs(args):
    fixture_sha = digest(args.g729_lib)
    if fixture_sha != RC2_SHA256["reference"]:
        raise ValueError("a fixture G.729 exige a biblioteca RC.2 Reference verificada")
    if args.transcoding_engine == "luminor" and args.rc2_lib is None:
        raise ValueError("informe --rc2-lib com a biblioteca RC.2 Optimized para Luminor")
    library = args.rc2_lib or args.g729_lib
    variant = "optimized" if args.transcoding_engine == "luminor" else "reference"
    library_sha = digest(library) if library != args.g729_lib else fixture_sha
    if library_sha != RC2_SHA256[variant]:
        raise ValueError(f"biblioteca diferente da variante RC.2 {variant} qualificada")
    return library, {
        "transcoding_engine": args.transcoding_engine,
        "rtpengine_preload": {"path": str(library), "variant": variant, "sha256": library_sha},
        "fixture_encoder": {"path": str(args.g729_lib), "variant": "reference", "sha256": fixture_sha},
    }


def inner(args):
    parent_net, parent_user = args.parent
    configure_network(parent_net, parent_user)
    from media import ensure_g729
    sys.path.insert(0, str(LAB))
    from rtpengine_ng import exchange

    out = args.out
    library, codecs = verified_codecs(args)
    env = dict(os.environ, LD_LIBRARY_PATH=f"{args.runtime / 'lib'}:{args.runtime / 'modules'}")
    config = render(out, args.runtime, env)
    tone = ensure_g729(out / "fixture-880hz.g729", args.g729_lib, 880, 2)
    path = out / "path"
    path.mkdir(mode=0o700)
    wrapper(path, "sipp", csv(args.gen_cpus), args.sipp, "-nostdin")
    wrapper(path, "tcpdump", str(args.capture_cpu), shutil.which("tcpdump"), "-Z", "root")
    generator_env = dict(os.environ, PATH=f"{path}:{PATH}", LUMINOR_MIXED_LINK="lo",
                         LUMINOR_MIXED_CPS=str(args.cps))
    rtp_argv = [str(args.runtime / "bin/rtpengine"), "--config-file=none", "--table=-1",
                "--foreground", "--log-stderr", f"--interface={SBC}", "--listen-ng=127.0.0.1:2223",
                "--port-min=20000", "--port-max=23999", "--delete-delay=0",
                f"--num-threads={len(args.sbc_cpus)}"]
    sip_argv = [str(args.runtime / "bin/opensips"), "-m", "128", "-F", "-P", str(out / "opensips.pid"),
                "-f", str(config)]

    def ping():
        try:
            return exchange({"command": "ping"}, timeout=0.15).get("result") == "pong"
        except OSError:
            return False

    def inventory():
        return exchange({"command": "list", "limit": 64})

    def empty(data):
        return data.get("result") == "ok" and data.get("calls") == []

    with ExitStack() as stack:
        def spawn(argv, name, spawn_env):
            with (out / f"{name}.log").open("x") as log:
                process = subprocess.Popen(
                    ["taskset", "-c", csv(args.sbc_cpus), *argv],
                    env=spawn_env, stdout=log, stderr=subprocess.STDOUT,
                )
            stack.callback(stop, process)
            return process

        media = spawn(rtp_argv, "rtpengine", dict(env, LD_PRELOAD=str(library)))
        wait_ready(media, ping, "RTPengine")
        sip = spawn(sip_argv, "opensips", env)
        wait_ready(sip, lambda: f"{SBC}:5060" in subprocess.check_output(
            ["ss", "-Hlun", "sport = :5060"], text=True, timeout=2).split(), "OpenSIPS")
        observed = {"rtpengine": process_info(media.pid), "opensips": process_info(sip.pid)}
        write(out / "engines.json", observed)
        for label, argv in (("rtpengine", rtp_argv), ("opensips", sip_argv)):
            if observed[label]["argv"] != argv or observed[label]["exe_sha256"] != digest(Path(argv[0])):
                raise RuntimeError(f"binário ou argumentos efetivos divergentes em {label}")
        mapped = [path for path in observed["rtpengine"]["libraries"] if Path(path).name.startswith("libbcg729.so")]
        if mapped != [str(library)] or digest(Path(mapped[0])) != codecs["rtpengine_preload"]["sha256"]:
            raise RuntimeError("biblioteca RC.2 mapeada diverge da variante selecionada")
        initial = inventory()
        write(out / "ng-before.json", initial)
        if not empty(initial):
            raise RuntimeError("inventário NG inicial não vazio ou sem confirmação")
        write(out / "ng-statistics-before.json", exchange({"command": "statistics"}))

        generator = ["taskset", "-c", csv(args.gen_cpus), "bash", LAB / "run-mixed-cdr-generator.sh",
                     str(args.seconds), tone, out / "generator"]
        # Encerrar com o grupo privado se o gerador desrespeitar seu prazo.
        with (out / "generator.log").open("x") as log:
            process = subprocess.Popen(generator, env=generator_env, stdout=log, stderr=subprocess.STDOUT)
            stack.callback(stop, process)
            code = process.wait(timeout=args.seconds + 80)
        final = inventory()
        write(out / "ng-after.json", final)
        write(out / "ng-statistics-after.json", exchange({"command": "statistics"}))
        if code or media.poll() is not None or sip.poll() is not None or not empty(final):
            raise RuntimeError(f"canário reprovado (gerador={code}, inventário final={final})")
        report = json.loads((out / "generator/summary.json").read_bytes())
        if report["rtp_overlap_100ms_bins"] < 10:
            raise RuntimeError("captura sem dez intervalos de 100 ms com RTP nas quatro pernas")
        write(out / "result.json", {"status": "PASS_FUNCIONAL", "summary": report,
              "calls_per_class": args.seconds * args.cps, "cps_requested_per_class": args.cps,
              "scope": "mixed_media_loopback_canary", "fixture_sha256": digest(tone),
              "codec_libraries": codecs})
    return 0


def outer(args):
    if not hasattr(os, "sched_getaffinity"):
        raise ValueError("use um Linux de laboratório autorizado")
    resources = (*args.sbc_cpus, *args.gen_cpus, args.capture_cpu)
    if len(set(resources)) != len(resources) or not set(resources) <= os.sched_getaffinity(0):
        raise ValueError("CPUs lógicas do SBC, gerador e captura devem estar disponíveis e separadas")
    siblings = {cpu: Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list").read_text().strip()
                for cpu in resources}
    groups = [{siblings[cpu] for cpu in group} for group in (args.sbc_cpus, args.gen_cpus, (args.capture_cpu,))]
    if sum(map(len, groups)) != len(set().union(*groups)):
        raise ValueError("SBC, gerador e captura compartilham irmãos SMT")
    if not 10 <= args.seconds <= 300 or not 1 <= args.cps <= 80 or args.seconds * args.cps > 1200:
        raise ValueError("o gerador misto aceita 10–300 s, até 80 CPS por classe e até 1.200 chamadas por classe")
    args.sipp = args.sipp.resolve(strict=True)
    library, codecs = verified_codecs(args)
    if not args.sipp.is_file() or not os.access(args.sipp, os.X_OK):
        raise ValueError("informe um SIPp executável")
    for program in ("ip", "ss", "taskset", "unshare", "timeout", "ffmpeg", "tshark", "tcpdump"):
        if not shutil.which(program, path=PATH):
            raise ValueError(f"dependência ausente: {program}")
    args.out.mkdir(mode=0o700)
    with Path("/dev/shm/luminor-epoll-abba.lock").open("a") as reservation:
        fcntl.flock(reservation, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active = competitors()
        write(args.out / "preflight.json", active)
        if active:
            raise ValueError("bancada ocupada no pré-teste")
        manifest = runtime_manifest(args.runtime)
        shutil.copyfile(manifest, args.out / "runtime.sha256")
        sources = (SCRIPT, HERE / "run.py", manifest, args.sipp, args.g729_lib, library, COMPILER, TEMPLATE,
                   REPO / "benchmarks/capacity-cps10/generator/media.py", LAB / "rtpengine_ng.py",
                   LAB / "run-mixed-cdr-generator.sh", LAB / "verify-mixed-cdr-rtp.py",
                   *(LAB / "sipp" / name for name in ("p0-uac.xml", "p0-uas.xml", "p0-uas-g729.xml",
                                                      "check-pcma-tones.py")))
        write(args.out / "inputs.json", {str(path): digest(path) for path in sources})
        write(args.out / "codec-libraries.json", codecs)
        write(args.out / "environment.json",
              {"kernel": os.uname().release, "configuration": vars(args), "thread_siblings": siblings,
               "git_revision": subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()
               if shutil.which("git") else None})
        with preserve_scratch_on_error() as scratch:
            command = [
                "timeout", "--kill-after=15", str(args.seconds + 120),
                "unshare", "--user", "--map-root-user", "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
                sys.executable, "-B", str(SCRIPT), *sys.argv[1:], "--evidence", str(scratch),
                "--parent", os.readlink("/proc/self/ns/net"), os.readlink("/proc/self/ns/user"),
            ]
            env = {key: value for key, value in os.environ.items() if not key.startswith(("LD_", "PYTHON", "LUMINOR_"))}
            env.update(PATH=PATH, PYTHONDONTWRITEBYTECODE="1")
            samples, shared = 0, False
            with (args.out / "launcher.log").open("x") as log, (args.out / "occupancy.jsonl").open("x") as occupancy:
                process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
                try:
                    while True:
                        outside = competitors(process.pid)
                        occupancy.write(json.dumps({"epoch": time.time(), "outside": outside}) + "\n")
                        occupancy.flush()
                        samples += 1
                        shared |= bool(outside)
                        try:
                            code = process.wait(timeout=1)
                            break
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    stop(process)
                    shutil.copytree(scratch, args.out / "proof")
            write(args.out / "execution.json", {"exit_code": code, "bench_shared": shared, "samples": samples,
                                                "argv": command})
            files = sorted(path for path in args.out.rglob("*") if path.is_file())
            (args.out / "manifest.sha256").write_text(
                "".join(f"{digest(path)}  {path.relative_to(args.out)}\n" for path in files), encoding="utf-8")
            return 3 if shared and not code else code


def main():
    def existing(value):
        return Path(value).resolve(strict=True)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=existing)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--g729-lib", required=True, type=existing, help="libbcg729.so.0 privada RC.2 Reference")
    parser.add_argument("--transcoding-engine", choices=("standard", "luminor"), default="standard",
                        help="selecione Luminor somente para o braço experimental")
    parser.add_argument("--rc2-lib", type=existing,
                        help="libbcg729.so.0 do RTPengine, obrigatória para Luminor")
    parser.add_argument("--sipp", type=existing, default=Path("/usr/bin/sipp"))
    parser.add_argument("--sbc-cpus", required=True, type=cpus)
    parser.add_argument("--gen-cpus", required=True, type=cpus)
    parser.add_argument("--capture-cpu", required=True, type=int)
    parser.add_argument("--seconds", type=int, default=10)
    parser.add_argument("--cps", type=int, default=4)
    parser.add_argument("--parent", nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--evidence", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.parent and args.evidence:
            args.out = args.evidence
            return inner(args)
        if args.parent or args.evidence:
            raise ValueError("argumentos internos incompletos")
        args.out = args.out.resolve()
        return outer(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
