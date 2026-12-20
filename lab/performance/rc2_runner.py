"""Execute Standard → Optimized → Optimized → Standard com o candidato em loopback."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import file_digest
import json
import mmap
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
from statistics import mean
import subprocess
import sys
import time

from hold_plan import RYZEN_SIPP_SHA256, hold_plan
from rc2_report import CODECS, capture_report, verify_ng


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lab"))
from rtpengine_ng import exchange

PROBE = runpy.run_path(str(ROOT / "lab/verify-rc2-dual-rtpengine.py"))
ORDER = ("reference", "optimized", "optimized", "reference")
CHOICES = {"reference": ("standard", 22230), "optimized": ("luminor_optimized", 22231)}
LIBRARY = {
    "reference": "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d",
    "optimized": "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b",
}
SOURCE = {
    "PCMA/source.g711": "f93d38cfa11e64d11866d4b5be8feaff77aa52e0fe63f279fe2c475b7a623f91",
    "PCMU/source.g711": "04414831955b95e62d595a0bcf15180f9375a15d58dbf9954c156635081a4eec",
    "source.g729": "82822be4f33d42c73132dd72a36bfc07be269412923a9f9ffa49c364f6d216cd",
}
BINARIES = ("bin/opensips", "bin/rtpengine", "opensips-example.cfg")
CALLS = 10
CAPS = 5
NATIVE_CPUS = ((0, 1), (2, 3))
RYZEN_CPUS = ((16, 18), (20, 22))
RYZEN_RUNTIME = Path("/tmp/luminor-rc2-ryzen/runtime")
CLOCK_TICKS = os.sysconf("SC_CLK_TCK") if os.name == "posix" else None


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def library_mappings(maps):
    rows = (line.split(maxsplit=5) for line in maps.splitlines())
    return {tuple(row[3:]) for row in rows if len(row) == 6 and "libbcg729.so" in row[5]}


def mapped_hash_overlay(pid, library):
    # Compare the same mapping view in both processes. OverlayFS can expose a
    # different device through stat() than the underlying device in /proc/maps.
    library = library.resolve(strict=True)
    with library.open("rb") as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ):
        expected = {row for row in library_mappings(Path("/proc/self/maps").read_text())
                    if row[2] == str(library)}
        observed = library_mappings(Path(f"/proc/{pid}/maps").read_text())
        if len(expected) != 1 or observed != expected:
            raise RuntimeError("O RTPengine não mapeou exclusivamente o ELF G.729 verificado")
        return file_digest(source, "sha256").hexdigest()


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temp.replace(path)


def start(cleanup, args, log, env):
    with log.open("xb") as stream:
        process = subprocess.Popen(args, stdout=stream, stderr=subprocess.STDOUT, env=env)
    cleanup.callback(PROBE["stop"], process)
    return process


def ready(process, check):
    until = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < until:
        if check():
            return
        time.sleep(0.05)
    raise RuntimeError(f"Processo {process.pid} indisponível na partida")


def cpu_ticks(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()
    return int(fields[19]), int(fields[11]) + int(fields[12])


def frequencies():
    return [float(line.split(":", 1)[1]) for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("cpu MHz")]


def statistics(port):
    reply = exchange({"command": "statistics"}, port=port)
    if reply.get("result") != "ok":
        raise ValueError("RTPengine não devolveu estatísticas")
    return reply["statistics"]["transcoders"]


def configure(cwd, modules, variant, codec):
    template = ROOT / "engines/opensips/templates/p1-trunks.example.json"
    profile = json.loads(template.read_bytes())
    profile["routes"] = [{**profile["routes"][0], "media_profile": "voz"}]
    profile["media_profiles"] = {"voz": {"caller": "rtp", "callee": "rtp",
                                        "transcoding_engine": CHOICES[variant][0]}}
    save(cwd / "profile.json", profile)
    config = cwd / "opensips.cfg"
    subprocess.run([sys.executable, "-B", str(ROOT / "engines/opensips/compile-trunks.py"),
                    str(cwd / "profile.json"), "--rc2-affinity", "--out", str(config)], check=True)
    original = config.read_text(encoding="utf-8")
    anchor = '    $var(rc2_set) = "43";'
    if not original.count(anchor):
        raise ValueError("Âncora RC.2 ausente na configuração gerada")
    relay = f'    $rtp_relay = "replace-origin replace-session-connection codec-mask-{codec} codec-transcode-G729";'
    config.write_text(f'mpath="{modules}/"\n' + original.replace(anchor, relay + "\n" + anchor), encoding="utf-8")
    original = (ROOT / "lab/sipp/p0-uac.xml").read_text(encoding="utf-8")
    (cwd / "uac.xml").write_text(render_uac(original, codec), encoding="utf-8")
    return config


def render_uac(original, codec):
    pt = CODECS[codec]
    return (original.replace("PCMA", codec).replace("RTP/AVP 8", f"RTP/AVP {pt}")
            .replace("rtpmap:8 ", f"rtpmap:{pt} ")
            .replace("uac.alaw,1,8", f"uac.g711,1,{pt},{codec}/8000"))


def cpu_list(cpus):
    return ",".join(map(str, cpus))


def render_rtp_uas(original):
    # A retransmitted final SIP response may cause the SBC to repeat the ACK.
    marker = '  <recv request="BYE"'
    if original.count(marker) != 1:
        raise ValueError("A fixture G.729 deve conter uma única recepção de BYE")
    optional_ack = '  <recv request="ACK" optional="true" advance_state="false"/>\n'
    return original.replace(marker, optional_ack + marker, 1)


def sipp(scenario, addr, port, calls, cpus=NATIVE_CPUS[1]):
    return ["taskset", "-c", cpu_list(cpus), "prlimit", "--nofile=1024:1024", "--", "sipp", "-sf", str(scenario), "-i", addr, "-p", "5060", "-mi", addr,
            "-min_rtp_port", str(port), "-max_rtp_port", str(port + max(200, 2*calls) - 1),
            "-m", str(calls), "-l", str(calls), "-timeout", "25s", "-timeout_error"]


def round_run(cwd, runtime, inputs, codec, variant, calls, caps, cpus=NATIVE_CPUS, *, direction_probe=None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
    env["LD_LIBRARY_PATH"] = f"{runtime}/lib:{runtime}/modules"
    config = configure(cwd, runtime / "modules", variant, codec)
    rtpengine, opensips = runtime / "bin/rtpengine", runtime / "bin/opensips"
    library = inputs / variant / "lib/libbcg729.so.0"
    source_g711, source_g729 = inputs / codec / "source.g711", inputs / "source.g729"
    (cwd / "uac.g711").symlink_to(source_g711)
    (cwd / "uas.g729").symlink_to(source_g729)
    uas_template = (ROOT / "lab/sipp/p0-uas-g729.xml").read_text(encoding="utf-8")
    (cwd / "uas.xml").write_text(render_rtp_uas(uas_template), encoding="utf-8")
    if direction_probe is not None:
        direction_probe.configure_endpoints(cwd)
    with (cwd / "parser.log").open("xb") as log:
        subprocess.run([str(opensips), "-C", "-f", str(config)], env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    old = Path.cwd()
    os.chdir(cwd)
    try:
        return run_processes(rtpengine, opensips, library, config, env, codec, variant,
                             source_g711, source_g729, calls, caps, cpus, direction_probe=direction_probe)
    finally:
        os.chdir(old)


def run_processes(rtpengine, opensips, library, config, env, codec, variant, source_g711, source_g729,
                  calls, caps, cpus, *, direction_probe=None, uas_sipp_options=()):
    sbc_cpus, generator_cpus = cpus
    _, ng = CHOICES[variant]
    capture = Path("call.pcap")
    with ExitStack() as cleanup:
        media = start(cleanup, ["taskset", "-c", cpu_list(sbc_cpus), str(rtpengine), "--config-file=none",
                                "--foreground", "--log-stderr", "--interface=192.168.56.20",
                                f"--listen-ng=127.0.0.1:{ng}", "--table=-1", "--delete-delay=0",
                                "--port-min=30000", f"--port-max={30000+max(100,4*calls+16)-1}"], Path("rtpengine.log"),
                      dict(env, LD_PRELOAD=str(library)))
        PROBE["ping"](ng, media)
        if statistics(ng):
            raise ValueError("O RTPengine começou com conversores ativos")
        mapped_hash = mapped_hash_overlay if cpus == RYZEN_CPUS else PROBE["mapped_hash"]
        mapped = mapped_hash(media.pid, library)
        if mapped != LIBRARY[variant] or os.sched_getaffinity(media.pid) != set(sbc_cpus):
            raise ValueError("ELF ou afinidade do RTPengine divergente")
        sip = start(cleanup, ["taskset", "-c", cpu_list(sbc_cpus), str(opensips), "-F", "-P", str(Path.cwd() / "opensips.pid"),
                               "-f", str(config)], Path("opensips.log"), env)
        listener = lambda: "192.168.56.20:5060" in subprocess.check_output(["ss", "-H", "-lun"], text=True)
        ready(sip, listener)
        trace = Path("tcpdump.log")
        capture_opts = ["--immediate-mode", "-U"] if calls <= CALLS else []
        capture_buffer_kib = 65536 if calls >= 400 else 16384
        cap = start(cleanup, ["taskset", "-c", cpu_list(generator_cpus), "tcpdump", "-B", str(capture_buffer_kib), *capture_opts, "-i", "lo",
                               "-w", str(capture),
                               "udp"], trace, env)
        ready(cap, lambda: "listening on" in trace.read_text())
        uas_args = sipp(Path("uas.xml"), "192.168.56.30", 22000, calls, generator_cpus)
        if codec == "OPUS":
            uas_args += ["-mp", "22000"]
        uas = start(cleanup, [*uas_args, *uas_sipp_options], Path("uas.log"), env)
        ready(uas, lambda: "192.168.56.30:5060" in subprocess.check_output(["ss", "-H", "-lun"], text=True))
        clock_before = frequencies()
        identity, before = cpu_ticks(media.pid)
        started = time.monotonic()
        uac_args = sipp(Path("uac.xml"), "192.168.56.10", 21000, calls, generator_cpus)
        if codec == "OPUS":
            uac_args += ["-mp", "21000"]
        uac = start(cleanup, uac_args + ["192.168.56.20:5060", "-r", str(caps), "-rp", "1000"],
                    Path("uac.log"), env)
        if cpus == RYZEN_CPUS:
            # Popen já executou taskset, mas a troca da máscara ainda pode estar pendente.
            ready(uac, lambda: os.sched_getaffinity(uac.pid) == set(generator_cpus))
            if os.sched_getaffinity(sip.pid) != set(sbc_cpus) or any(
                os.sched_getaffinity(p.pid) != set(generator_cpus) for p in (cap, uas)
            ):
                raise ValueError("Afinidade observada das engines, captura ou SIPp divergente")
        if direction_probe is not None:
            direction_probe.sample_call(ng)
        if uac.wait(timeout=27) or uas.wait(timeout=27):
            raise RuntimeError("SIPp encerrou com falha")
        elapsed = time.monotonic() - started
        end_id, after = cpu_ticks(media.pid)
        clock_after = frequencies()
        media_status = dict(line.split(":", 1) for line in Path(f"/proc/{media.pid}/status").read_text().splitlines())
        peak_bytes = int(media_status["VmHWM"].split()[0]) * 1024
        threads = int(media_status["Threads"].strip())
        ticks_invalid = after < before or (after == before and direction_probe is None)
        if end_id != identity or ticks_invalid or mapped_hash(media.pid, library) != mapped:
            raise ValueError("Amostras de CPU ou identidade do ELF sem validade")
        ng_after = statistics(ng)
        sessions = exchange({"command": "list", "limit": 20}, port=ng)
        if sessions.get("result") != "ok" or sessions.get("calls") != []:
            raise ValueError("RTPengine manteve chamadas depois dos BYEs")
        save(Path("ng-after.json"), ng_after)
        # Aguarde a aposentadoria dos blocos parciais da captura em buffer.
        time.sleep(0.25 if capture_opts else 2.0)
        cap.send_signal(signal.SIGINT)
        if cap.wait(timeout=5) or "0 packets dropped by kernel" not in trace.read_text().splitlines():
            raise ValueError("Captura descartou pacotes ou encerrou com erro")
        if direction_probe is None:
            verify_ng(ng_after, codec, calls)
    if direction_probe is None:
        report = capture_report(capture, codec, calls, source_g711, source_g729)
    else:
        report = direction_probe.validate(capture, codec, ng_after, source_g711, source_g729)
    seconds = (after - before) / CLOCK_TICKS
    return {**report, "perfil_sip_sha256": digest(config), "elf_sha256": mapped, "ng": ng_after, "ng_sessoes_finais": 0,
            "rtpengine_rss_pico_bytes": peak_bytes, "rtpengine_threads": threads,
            "cpu": {"processo_s": seconds, "janela_s": elapsed, "resolucao_s": 1 / CLOCK_TICKS,
                    "cpu_s_por_chamada": seconds / calls, "mhz_antes": clock_before, "mhz_depois": clock_after}}


def check_network(docker_ryzen):
    current_ns = os.readlink("/proc/self/ns/net")
    shares_pid_one = current_ns == os.readlink("/proc/1/ns/net")
    if docker_ryzen:
        if not Path("/.dockerenv").is_file() or not shares_pid_one:
            raise ValueError("Ryzen exige o namespace descartável do próprio contêiner Docker")
        for family in ("-4", "-6"):
            if subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"]).strip():
                raise ValueError("Namespace Docker tem rota padrão")
    elif shares_pid_one:
        raise ValueError("Use um namespace descartável de rede")
    links = json.loads(subprocess.check_output(["ip", "-j", "link"]))
    if [link["ifname"] for link in links] != ["lo"]:
        raise ValueError("Namespace deve conter apenas loopback")
    return current_ns


def ryzen_profile():
    import fcntl

    try:
        lock = Path("/reservation/bridge.lock").stat()
        fd = os.fstat(9)
        if (fd.st_dev, fd.st_ino) != (lock.st_dev, lock.st_ino):
            raise ValueError("O descritor do launcher não corresponde à trava Ryzen")
        fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        raise ValueError("Execute RC.2 Ryzen pelo launcher com a trava do volume") from error
    cpus = (*RYZEN_CPUS[0], *RYZEN_CPUS[1])
    if os.sched_getaffinity(0) != set(cpus):
        raise ValueError("Configure o cpuset Docker com as quatro CPUs reservadas do Ryzen")
    siblings = {str(cpu): Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
                .read_text(encoding="ascii").strip() for cpu in cpus}
    if len(set(siblings.values())) != len(cpus):
        raise ValueError("As CPUs do Ryzen compartilham irmãos SMT")
    binary = shutil.which("sipp")
    if binary is None or digest(Path(binary)) != RYZEN_SIPP_SHA256:
        raise ValueError("SIPp Ryzen diverge do binário pinado para a bancada")
    return {"ambiente": "docker_wsl2_ryzen", "irmaos_smt": siblings, "sipp_sha256": RYZEN_SIPP_SHA256}


def setup(runtime_index, inputs, *, docker_ryzen=False):
    check_network(docker_ryzen)
    index = json.loads(runtime_index.read_bytes())
    archived = index["diretorio"]
    runtime = RYZEN_RUNTIME.resolve(strict=True) if docker_ryzen else Path(archived).resolve(strict=True)
    origin = archived if docker_ryzen else str(runtime)
    if not re.fullmatch(r"/var/tmp/luminor-candidate-9ce3c17\.[A-Za-z0-9]+/runtime\.[A-Za-z0-9]+", str(origin)):
        raise ValueError("Runtime pareado fora da área reservada")
    if docker_ryzen and runtime != RYZEN_RUNTIME:
        raise ValueError("Runtime do Ryzen deve estar extraído no diretório local reservado")
    checked = {file: digest(runtime / file) for file in BINARIES}
    if checked != index["sha256"]:
        raise ValueError("Hashes do runtime pareado divergentes")
    for name, expected in {**SOURCE, **{f"{v}/lib/libbcg729.so.0": d for v, d in LIBRARY.items()}}.items():
        if digest(inputs / name) != expected:
            raise ValueError(f"Entrada RC.2 divergente: {name}")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for suffix in (10, 20, 30):
        subprocess.run(["ip", "addr", "add", f"192.168.56.{suffix}/32", "dev", "lo"], check=True)
    return runtime, checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--docker-ryzen", action="store_true")
    parser.add_argument("--series", type=int, choices=(1, 3), default=3)
    parser.add_argument("--calls", type=int, default=CALLS)
    parser.add_argument("--caps", type=int, default=CAPS)
    args = parser.parse_args()
    hold_plan(args.calls, args.caps, 30)
    if args.calls > 3*args.caps:
        parser.error("A fixture de quatro segundos exige rampa de até três segundos")
    os.umask(0o077)
    inputs = args.inputs.resolve(strict=True)
    cpus = RYZEN_CPUS if args.docker_ryzen else NATIVE_CPUS
    platform = ryzen_profile() if args.docker_ryzen else {}
    runtime, binaries = setup(args.runtime, inputs, docker_ryzen=args.docker_ryzen)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    report = {"escopo": "comparacao_exploratoria_local", "core": "9ce3c1744d85bc00feae68e2681fae94373be468",
              "iniciado_em_utc": datetime.now(timezone.utc).isoformat(), "runtime_sha256": binaries,
              "cpus_sbc": list(cpus[0]), "cpus_gerador": list(cpus[1]), "chamadas": args.calls, "caps": args.caps, "midia_s": 4,
              "ordem": list(ORDER), "series": args.series, "rodadas": [], "status": "EM_ANDAMENTO"}
    if args.docker_ryzen:
        report.update(platform, namespace_rede=os.readlink("/proc/self/ns/net"))
    checkpoint = out / "comparacao.json"
    save(checkpoint, report)
    for iteration in range(1, args.series + 1):
        for codec in CODECS:
            for index, variant in enumerate(ORDER, 1):
                path = out / f"serie-{iteration}-{codec}-{index}-{variant}"
                path.mkdir(mode=0o700)
                row = {"serie": iteration, "codec": codec, "ordem": index, "engine": variant,
                       "diretorio": path.name, "status": "EM_ANDAMENTO"}
                report["rodadas"].append(row)
                save(checkpoint, report)
                print(path.name, flush=True)
                try:
                    row.update(round_run(path, runtime, inputs, codec, variant, args.calls, args.caps, cpus),
                               status="PASS_EXPLORATORIO")
                except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
                    row.update(status="INVALIDO", motivo=str(error))
                    report["status"] = "INVALIDO"
                    save(checkpoint, report)
                    raise
                save(checkpoint, report)
    report["status"] = "PASS_EXPLORATORIO"
    report["cpu_media_s_por_chamada"] = {
        codec: {v: mean(row["cpu"]["cpu_s_por_chamada"] for row in report["rodadas"]
                       if row["codec"] == codec and row["engine"] == v) for v in CHOICES}
        for codec in CODECS
    }
    save(checkpoint, report)


if __name__ == "__main__":
    main()
