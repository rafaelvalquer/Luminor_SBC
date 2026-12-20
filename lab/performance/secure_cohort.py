"""Piloto SDES-PCMA com mTLS nas duas pernas, 1 a 25 chamadas dentro da bancada privada."""
import argparse
import asyncio
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time
import traceback

from bridge_internal_latency import NG_PORT
from hold_sip import SBC
from rc2_direction_probe import lightsail_profile
from rc2_runner import NATIVE_CPUS, PROBE, ROOT, RYZEN_CPUS, cpu_list, digest, ready, ryzen_profile, save, setup, start
from secure_cohort_endpoints import run_endpoints, sdes_fixture
from secure_cohort_media import PROFILES
from secure_cohort_proof import verify
from transport_cohort import capture_profile, idle, module_evidence, verify_compiler
from transport_tls import fixtures, listens, verify_tls_fixtures
from transport_tls_proof import verify_tls


def prepare(directory, runtime, profile, baseline):
    model = json.loads((ROOT / "engines/opensips/templates/p1-trunks.example.json").read_bytes())
    model["trunks"] = [dict(t, transport="tls", port=5061) for t in model["trunks"] if t["id"] in ("pbx", "operator_a")]
    model["routes"] = [dict(model["routes"][0], media_profile="secure")]
    caller, callee = ("sdes" if secure else "rtp" for secure in PROFILES[profile])
    model["media_profiles"] = {"secure": {"caller": caller, "callee": callee, "allowed_codecs": ["PCMA"]}}
    model["tls"] = {key: str(directory / filename) for key, filename in (
        ("certificate", "sbc.pem"), ("private_key", "sbc-key.pem"), ("ingress_ca", "ca.pem"), ("egress_ca", "ca.pem"))}
    save(Path("profile.json"), model)
    config = Path("opensips.cfg").resolve()
    subprocess.run([sys.executable, "-B", str(ROOT / "engines/opensips/compile-trunks.py"), "profile.json",
                    "--out", str(config)], check=True)
    text = config.read_text()
    required = {f"socket=tls:{SBC}:5061", 'loadmodule "proto_tls.so"',
                'modparam("tls_mgm", "verify_cert", "[p1_ingress]1")',
                'modparam("tls_mgm", "require_cert", "[p1_ingress]1")',
                'modparam("tls_mgm", "verify_cert", "[p1_egress]1")'}
    if not required.issubset(text.splitlines()):
        raise ValueError("Perfil de confiança mTLS incompleto")
    modules = module_evidence(runtime, re.findall(r'^loadmodule "([^"]+)"$', text, re.M))
    for module in ("b2b_logic", "rtp_relay"):
        if modules["modulos_sha256"].get(module + ".so") != baseline[module + "_sha256"]:
            raise ValueError(f"Módulo {module} difere do candidato SDES comprovado")
    config.write_text(f'mpath="{runtime / "modules"}/"\n' + text)
    return config, modules


def run(runtime, calls, cpus, directory, profile, baseline, progress):
    progress["etapa"] = "preparacao_sdes"
    sdes_fixture()  # Verifique o binding normal de libSRTP antes de abrir listeners.
    certs = fixtures(directory)
    config, modules = prepare(directory, runtime, profile, baseline)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("LD_") and k != "SSLKEYLOGFILE"}
    clean["LC_ALL"] = "C"
    engine_env = dict(clean, LD_LIBRARY_PATH=f"{runtime}/lib:{runtime}/modules")
    opensips = str(runtime / "bin/opensips")
    with Path("parser.log").open("xb") as log:
        subprocess.run([opensips, "-C", "-f", str(config)], stdout=log, stderr=subprocess.STDOUT, env=engine_env, check=True)
    engine = ["taskset", "-c", cpu_list(cpus[0])]
    generator = ["taskset", "-c", cpu_list(cpus[1])]
    capture, trace, proxy_log = Path("call.pcap"), Path("tcpdump.log"), Path("tls-endpoints.log")
    opts, delay = capture_profile(calls)
    progress["etapa"] = "inicializacao_da_bancada"
    with ExitStack() as cleanup:
        media = start(cleanup, [*engine, str(runtime / "bin/rtpengine"), "--config-file=none", "--foreground",
                      "--log-stderr", f"--interface={SBC}", f"--listen-ng=127.0.0.1:{NG_PORT}", "--table=-1",
                      "--delete-delay=0", "--port-min=30000", f"--port-max={30000+max(100,4*calls+16)-1}"],
                      Path("rtpengine.log"), engine_env)
        PROBE["ping"](NG_PORT, media)
        idle()
        sip = start(cleanup, [*engine, opensips, "-F", "-P", str(Path("opensips.pid").resolve()), "-f", str(config)],
                    Path("opensips.log"), engine_env)
        ready(sip, lambda: listens(SBC, 5061))
        cap = start(cleanup, [*generator, "tcpdump", *opts, "-B", "16384", "-s", "0", "-i", "lo",
                              "-w", str(capture), "ip"], trace, clean)
        ready(cap, lambda: "listening on" in trace.read_text())
        proxy = start(cleanup, [*generator, sys.executable, "-B", "-u", str(ROOT / "lab/sipp/p1-tls-endpoints.py"),
                                str(directory)], proxy_log, clean)
        ready(proxy, lambda: "READY" in proxy_log.read_text().splitlines())
        progress["etapa"] = "dialogos_e_midia"
        previous = os.sched_getaffinity(0)
        os.sched_setaffinity(0, cpus[1])
        try:
            result = asyncio.run(run_endpoints(calls, profile))
        finally:
            os.sched_setaffinity(0, previous)
        progress["etapa"] = "drenagem_e_captura"
        save(Path("endpoints.json"), result)
        idle()
        if any(p.poll() is not None for p in (sip, media, proxy)):
            raise RuntimeError("Engine ou proxy encerrou antes da drenagem")
        time.sleep(delay)
        cap.send_signal(signal.SIGINT)
        if cap.wait(timeout=5) or "0 packets dropped by kernel" not in trace.read_text().splitlines():
            raise ValueError("Captura da coorte incompleta")
    progress["etapa"] = "correlacao_mtls"
    mtls = verify_tls(capture, proxy_log)
    progress["etapa"] = "correlacao_sip_ng_midia"
    proof = verify(capture, profile, result)
    return dict(result, **proof, mtls=mtls, certificados_publicos_sha256=certs, **modules,
                pcap_sha256=digest(capture), perfil_sip_sha256=digest(config), descartes_captura_kernel=0)


def failure_kind(error):
    categories = ((TimeoutError, "tempo_excedido"), (ImportError, "dependencia_ausente"),
                  (subprocess.SubprocessError, "processo_externo"), (OSError, "sistema_operacional"),
                  ((ValueError, KeyError, IndexError), "validacao"), (ExceptionGroup, "tarefas_concorrentes"))
    return next((name for types, name in categories if isinstance(error, types)), "execucao")


def save_failure(target, proof, error):
    # As mensagens de exceção podem conter SDP. Grave apenas os pontos de falha e a categoria.
    kind = failure_kind(error)
    save(target, dict(proof, status="INVALIDO", motivo=kind))
    pending = [error]
    path = target.with_name("diagnostico-privado.log")
    with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as log:
        while pending:
            current = pending.pop()
            print(failure_kind(current), file=log)
            for frame, line in traceback.walk_tb(current.__traceback__):
                code = frame.f_code
                print(f"  {Path(code.co_filename).name}:{line} {code.co_name}", file=log)
            if isinstance(current, BaseExceptionGroup):
                pending.extend(reversed(current.exceptions))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("runtime", "inputs", "evidencias"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--chamadas", type=int, choices=range(1, 26), metavar="1-25", required=True)
    parser.add_argument("--perfil", choices=sorted(PROFILES), required=True)
    machine = parser.add_mutually_exclusive_group()
    machine.add_argument("--lightsail-local", action="store_true")
    machine.add_argument("--docker-ryzen", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    private = Path(os.environ.get("RUNTIME_DIRECTORY", "")).resolve(strict=True)
    if (private.parent != Path("/run") or not re.fullmatch(r"luminor-perf-generator-[0-9a-f]{12}", private.name)
            or private.stat().st_uid != os.geteuid() or private.stat().st_mode & 0o077):
        parser.error("É necessário o RuntimeDirectory privado da unidade transitória")
    platform, cpus = {}, NATIVE_CPUS
    if args.lightsail_local:
        platform, cpus = lightsail_profile(), ((0,), (1,))
    elif args.docker_ryzen:
        platform, cpus = ryzen_profile(), RYZEN_CPUS
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    target = out / "piloto.json"
    proof = dict(platform, transporte="tls", modo="SDES-PCMA userspace", perfil=args.perfil, chamadas=args.chamadas,
                 cpus_sbc=cpus[0], cpus_gerador=cpus[1], inicio_utc=datetime.now(timezone.utc).isoformat(),
                 p99_interno_ms=None, motivo_p99_interno="Sinalização clara observada nas pontas dos proxies",
                 status="EM_ANDAMENTO", etapa="validacao_do_runtime")
    save(target, proof)
    try:
        runtime, hashes = setup(args.runtime, args.inputs.resolve(strict=True), docker_ryzen=args.docker_ryzen)
        baseline = json.loads((ROOT / "lab/performance/evidence/secure-media-lightsail.json").read_bytes())["runtime"]
        for binary in ("opensips", "rtpengine"):
            if hashes["bin/" + binary] != baseline[binary + "_sha256"]:
                raise ValueError(f"Executável {binary} difere do candidato SDES comprovado")
        proof.update(runtime_sha256=hashes, compilador_templates_sha256_lf=verify_compiler(),
                     fixtures_tls_sha256_lf=verify_tls_fixtures(),
                     fixture_sdes_sha256_lf=sha256((ROOT / "lab/sipp/sdes-uas.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest())
        os.chdir(out)
        with tempfile.TemporaryDirectory(prefix="sdes-", dir=private) as temp:
            proof.update(run(runtime, args.chamadas, cpus, Path(temp), args.perfil, baseline, proof))
        proof.update(status="PASS_EXPLORATORIO", etapa="concluido")
    except Exception as error:
        try:
            save_failure(target, proof, error)
        except OSError:
            raise SystemExit("Falha ao gravar o diagnóstico privado da rodada SDES.") from None
        raise SystemExit("Falha no ensaio SDES. Consulte o diagnóstico privado da rodada.") from None
    save(target, proof)


if __name__ == "__main__":
    main()
