"""Prove a política AUTO com fallback real no Docker/WSL2 Ryzen, por coorte Bridge PCMA/SIP TCP."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from bridge_internal_latency import NG_PORT
from hold_sip import SBC, UAC, UAS
from rc2_runner import (PROBE, ROOT, RYZEN_CPUS, cpu_list, digest, ready,
                        ryzen_profile, save, setup, sipp, start)
from standard_transcoding_load import CohortProbe
from transport_cohort import (capture_profile, idle, listens, prepare, runtime_identity,
                              verify_compiler)
from transport_cohort_proof import inspect


AUTO_DECISION = "RTPengine AUTO: userspace fallback: kernel module is unavailable in this environment"
POLICY_SHA256 = "5164a733a37dc52df60b8fb2f47f7df3859416c789bdbcc3511da64eb78aa3d9"
WRAPPER_SHA256 = "8bf30be5bfa976affb4356d3d49f28e063da588ca362d4dd6ca93a289b8a00a5"


def read_pinned(path, expected):
    contents = path.read_bytes().replace(b"\r\n", b"\n")
    if sha256(contents).hexdigest() != expected:
        raise ValueError(f"Arquivo de política divergente: {path.name}")
    return contents


def require_kernel_absent():
    try:
        Path("/proc/rtpengine/control").stat()
    except FileNotFoundError:
        return
    raise ValueError("A sonda WSL2 exige indisponibilidade real do módulo kernel")


def auto_identity(binary, log, pid, proc_root=Path("/proc")):
    require_kernel_absent()
    process = proc_root / str(pid)
    command = process.joinpath("cmdline").read_bytes().rstrip(b"\0").split(b"\0")
    if process.joinpath("exe").resolve(strict=True) != binary.resolve(strict=True):
        raise ValueError("AUTO não executou o binário RTPengine pareado")
    if [arg for arg in command if arg.startswith(b"--table=")] != [b"--table=-1"]:
        raise ValueError("AUTO não selecionou apenas a tabela userspace")
    if b"--no-fallback" in command:
        raise ValueError("AUTO executado com opção no-fallback")
    if [line for line in log.read_text(encoding="utf8").splitlines()
            if line.startswith("RTPengine AUTO:")] != [AUTO_DECISION]:
        raise ValueError("Log não comprova fallback AUTO pela ausência do módulo")
    return {"decisao": AUTO_DECISION, "table": -1, "binario_sha256": digest(binary),
            "pid": pid, "controle_kernel_presente": False}


def auto_prepare(binary, calls):
    require_kernel_absent()
    policy = read_pinned(ROOT / "installer/rtpengine-runtime.py", POLICY_SHA256)
    wrapper = read_pinned(ROOT / "lab/performance/routed_auto.py", WRAPPER_SHA256)
    Path("installer").mkdir(mode=0o700)
    Path("installer/rtpengine-runtime.py").write_bytes(policy)
    Path("routed_auto.py").write_bytes(wrapper)
    Path("auto-runtime.sha256").write_text(f"{digest(binary)}  rtpengine\n", encoding="ascii")
    config = Path("auto-media.conf")
    config.write_text(
        f"[rtpengine]\ninterface = {SBC}\nlisten-ng = 127.0.0.1:{NG_PORT}\n"
        f"port-min = 30000\nport-max = {30000 + max(100, 4*calls + 16) - 1}\n"
        "delete-delay = 0\noffer-timeout = 15\nsilent-timeout = 15\ntimeout = 15\n",
        encoding="ascii")
    return config.resolve()


def run(runtime, calls):
    # Reutilize as mesmas fixtures e a comprovação individual SIP/NG/RTP
    # da coorte TCP já medida; somente a partida da mídia usa a política AUTO.
    cpus = RYZEN_CPUS
    config, hashes, modules = prepare(runtime)
    binary = runtime / "bin/rtpengine"
    opensips = str(runtime / "bin/opensips")
    auto_config = auto_prepare(binary, calls)
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("LD_", "LUMINOR_MEDIA_"))}
    env.update(LD_LIBRARY_PATH=f"{runtime}/lib:{runtime}/modules", LC_ALL="C")
    engine_env = dict(env, LUMINOR_MEDIA_MODE="AUTO", LUMINOR_MEDIA_KERNEL_TABLE="42",
                      LUMINOR_MEDIA_NFT_CHAIN="lpbench_rtp")
    with Path("parser.log").open("xb") as log:
        subprocess.run([opensips, "-C", "-f", str(config)], env=env,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    engine = ["taskset", "-c", cpu_list(cpus[0])]
    generator = ["taskset", "-c", cpu_list(cpus[1])]
    probe = CohortProbe("PCMA", calls)
    capture = Path("call.pcap")
    media_log = Path("rtpengine.log")
    with ExitStack() as cleanup:
        media = start(cleanup, [*engine, sys.executable, "-B", "routed_auto.py",
                                str(binary), str(auto_config)], media_log, engine_env)
        PROBE["ping"](NG_PORT, media)
        before = auto_identity(binary, media_log, media.pid)
        idle()
        sip = start(cleanup, [*engine, opensips, "-F", "-P", str(Path("opensips.pid").resolve()),
                              "-f", str(config)], Path("opensips.log"), env)
        ready(sip, lambda: listens(SBC))
        trace = Path("tcpdump.log")
        capture_options, flush_delay = capture_profile(calls)
        cap = start(cleanup, [*generator, "tcpdump", *capture_options, "-B", "16384", "-s", "0",
                              "-i", "lo", "-w", str(capture), "ip"], trace, env)
        ready(cap, lambda: "listening on" in trace.read_text())
        uas = start(cleanup, [*sipp(Path("uas.xml"), UAS, 22000, calls, cpus[1]), "-t", "t1"], Path("uas.log"), env)
        ready(uas, lambda: listens(UAS))
        uac = start(cleanup, [*sipp(Path("uac.xml"), UAC, 21000, calls, cpus[1]), "-t", "t1",
                              f"{SBC}:5060", "-r", str(calls), "-rp", "1000"], Path("uac.log"), env)
        probe.sample_call(NG_PORT)
        if uac.wait(timeout=27) or uas.wait(timeout=27):
            raise RuntimeError("O SIPp não completou a coorte AUTO nas duas pernas TCP")
        idle()
        if any(proc.poll() is not None for proc in (sip, media)):
            raise RuntimeError("Uma engine encerrou antes da drenagem")
        after = auto_identity(binary, media_log, media.pid)
        if before != after:
            raise ValueError("Identidade ou modo AUTO mudou entre partida e drenagem")
        time.sleep(flush_delay)
        cap.send_signal(signal.SIGINT)
        if cap.wait(timeout=5) or "0 packets dropped by kernel" not in trace.read_text().splitlines():
            raise ValueError("Captura incompleta")
    report = inspect(capture, calls, probe.samples, hashes)
    return dict(report, auto_antes=before, auto_depois=after, tabela_dedicada_solicitada=42,
                politica_sha256_lf=POLICY_SHA256, wrapper_sha256_lf=WRAPPER_SHA256,
                configuracao_auto_sha256=digest(auto_config), ng_sessoes_iniciais=0,
                ng_sessoes_finais=0, pcap_sha256=digest(capture), fontes_sha256=hashes,
                captura_opcoes=capture_options, perfil_sip_sha256=digest(config),
                descartes_captura_kernel=0, **modules)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("runtime", "inputs", "evidencias"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--chamadas", type=int, choices=range(1, 11), metavar="1-10", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    platform = ryzen_profile()
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    target = out / "piloto.json"
    proof = dict(platform, transporte="tcp", modo="AUTO Bridge PCMA", chamadas=args.chamadas,
                 caps_configurados=args.chamadas, cpus_sbc=RYZEN_CPUS[0], cpus_gerador=RYZEN_CPUS[1],
                 inicio_utc=datetime.now(timezone.utc).isoformat(), status="EM_ANDAMENTO")
    save(target, proof)
    try:
        runtime, hashes = setup(args.runtime, args.inputs.resolve(strict=True), docker_ryzen=True)
        baseline = json.loads((ROOT / "lab/performance/evidence/sip-tcp-lightsail.json").read_bytes())
        proof.update(runtime_identity(hashes, baseline["sha256_runtime_pareado"]))
        proof["compilador_templates_sha256_lf"] = verify_compiler()
        os.chdir(out)
        proof.update(run(runtime, args.chamadas))
        proof["meta_p99_atendida"] = proof["latencia_interna"]["ms"]["p99"] <= 5
        proof["status"] = "PASS_EXPLORATORIO" if proof["meta_p99_atendida"] else "FAIL_P99_INTERNO"
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, subprocess.SubprocessError) as error:
        save(target, dict(proof, status="INVALIDO", motivo=str(error)))
        raise
    save(target, proof)


if __name__ == "__main__":
    main()
