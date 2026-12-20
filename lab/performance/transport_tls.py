"""Execute a coorte privada SIP/mTLS com Bridge PCMA e mídia RTP nas duas pernas."""
import argparse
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

from bridge_internal_latency import NG_PORT
from hold_rtp import generate
from hold_sip import SBC, UAC, UAS
from rc2_direction_probe import lightsail_profile
from rc2_runner import NATIVE_CPUS, PROBE, ROOT, cpu_list, digest, ready, save, setup, sipp, start
from standard_transcoding_load import CohortProbe
from transport_cohort import capture_profile, idle, module_evidence, runtime_identity, verify_compiler
from transport_cohort_proof import inspect
from transport_tls_proof import clear_messages, verify_tls


def verify_tls_fixtures():
    expected = {"lab/generate-tls-lab-pki.sh": "db1235f5bd721a2730c2afeaabbce4a15070b7c40513ad5a39777c55896651b7",
                "lab/sipp/p1-tls-endpoints.py": "116fb57c9215bfa78fc45622660f69b05f55c4e236e06f39799b386f478eb2a0"}
    for name, checksum in expected.items():
        if sha256((ROOT / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest() != checksum:
            raise ValueError(f"Fixture TLS/P1 divergente: {name}")
    return expected


def fixtures(directory):
    script = ROOT / "lab/generate-tls-lab-pki.sh"
    with Path("pki.log").open("xb") as log:
        subprocess.run(["bash", str(script), str(directory), "Luminor-Perf-Private", "sbc", "uac", "uas"],
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    certs = {}
    for name in ("sbc", "uac", "uas"):
        pem = str(directory / f"{name}.pem")
        for purpose in ("sslclient", "sslserver"):
            subprocess.run(["openssl", "verify", "-purpose", purpose, "-CAfile", str(directory / "ca.pem"), pem],
                           check=True, stdout=subprocess.DEVNULL)
        certs[name] = digest(Path(pem))
    certs["ca"] = digest(directory / "ca.pem")
    return certs


def prepare(directory, runtime):
    profile = json.loads((ROOT / "engines/opensips/templates/p1-trunks.example.json").read_bytes())
    profile["trunks"] = [dict(t, transport="tls", port=5061) for t in profile["trunks"] if t["id"] in ("pbx", "operator_a")]
    profile["routes"] = [profile["routes"][0]]
    profile["tls"] = {key: str(directory / filename) for key, filename in (
        ("certificate", "sbc.pem"), ("private_key", "sbc-key.pem"), ("ingress_ca", "ca.pem"), ("egress_ca", "ca.pem"))}
    save(Path("profile.json"), profile)
    config = Path("opensips.cfg").resolve()
    subprocess.run([sys.executable, "-B", str(ROOT / "engines/opensips/compile-trunks.py"), "profile.json",
                    "--out", str(config)], check=True)
    text = config.read_text()
    required = {f"socket=tls:{SBC}:5061", 'loadmodule "proto_tls.so"',
                'modparam("tls_mgm", "verify_cert", "[p1_ingress]1")',
                'modparam("tls_mgm", "require_cert", "[p1_ingress]1")',
                'modparam("tls_mgm", "verify_cert", "[p1_egress]1")'}
    if not required.issubset(text.splitlines()):
        raise ValueError("Perfil mTLS incompleto no compilador da bancada")
    config.write_text(f'mpath="{runtime / "modules"}/"\n' + text)
    modules = module_evidence(runtime, re.findall(r'^loadmodule "([^"]+)"$', text, re.M))
    for name in ("uac", "uas"):
        scenario = (ROOT / f"lab/sipp/p0-{name}.xml").read_text().replace("[transport]", "TLS")
        if name == "uac":
            scenario = scenario.replace("[remote_ip]:[remote_port]", f"{SBC}:5061").replace("INVITE sip:7000", "INVITE sips:7000")
        else:
            scenario = scenario.replace("[local_port]", "5061")
        Path(f"{name}.xml").write_text(scenario)
    generate(4)
    return config, {UAC: digest(Path("uac.alaw")), UAS: digest(Path("uas.alaw"))}, modules


def listens(address, port):
    return any(line.split()[3] == f"{address}:{port}" for line in
               subprocess.check_output(["ss", "-H", "-lnt"], text=True).splitlines())


def endpoint(side, calls, cpus):
    addr, media_port, sip_port = (UAC, 21000, 5061) if side == "uac" else (UAS, 22000, 5071)
    command = sipp(Path(f"{side}.xml"), addr, media_port, calls, cpus)
    command[command.index("-p") + 1] = str(sip_port)
    command += ["-t", "t1"]
    if side == "uac":
        command += [f"{SBC}:5070", "-r", str(calls), "-rp", "1000"]
    return command


def run(runtime, calls, cpus, directory):
    certs = fixtures(directory)
    config, hashes, modules = prepare(directory, runtime)
    clean = {key: value for key, value in os.environ.items() if not key.startswith("LD_") and key != "SSLKEYLOGFILE"}
    clean["LC_ALL"] = "C"
    engine_env = dict(clean, LD_LIBRARY_PATH=f"{runtime}/lib:{runtime}/modules")
    opensips = str(runtime / "bin/opensips")
    with Path("parser.log").open("xb") as log:
        subprocess.run([opensips, "-C", "-f", str(config)], stdout=log, stderr=subprocess.STDOUT, env=engine_env, check=True)
    engine = ["taskset", "-c", cpu_list(cpus[0])]
    generator = ["taskset", "-c", cpu_list(cpus[1])]
    probe = CohortProbe("PCMA", calls)
    capture, trace, proxy_log = Path("call.pcap"), Path("tcpdump.log"), Path("tls-endpoints.log")
    opts, delay = capture_profile(calls)
    proxy_script = ROOT / "lab/sipp/p1-tls-endpoints.py"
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
        cap = start(cleanup, [*generator, "tcpdump", *opts, "-B", "16384", "-s", "0", "-i", "lo", "-w",
                              str(capture), "ip"], trace, clean)
        ready(cap, lambda: "listening on" in trace.read_text())
        tls = start(cleanup, [*generator, sys.executable, "-B", "-u", str(proxy_script), str(directory)], proxy_log, clean)
        ready(tls, lambda: "READY" in proxy_log.read_text().splitlines())
        uas = start(cleanup, endpoint("uas", calls, cpus[1]), Path("uas.log"), clean)
        ready(uas, lambda: listens(UAS, 5071))
        uac = start(cleanup, endpoint("uac", calls, cpus[1]), Path("uac.log"), clean)
        probe.sample_call(NG_PORT)
        if uac.wait(timeout=27) or uas.wait(timeout=27):
            raise RuntimeError("O SIPp não completou a coorte TLS em ambas as pontas")
        idle()
        if any(proc.poll() is not None for proc in (sip, media, tls)):
            raise RuntimeError("Engine ou proxy encerrou antes da drenagem")
        time.sleep(delay)
        cap.send_signal(signal.SIGINT)
        if cap.wait(timeout=5) or "0 packets dropped by kernel" not in trace.read_text().splitlines():
            raise ValueError("Captura incompleta")
    tls_report = verify_tls(capture, proxy_log)
    proof = inspect(capture, calls, probe.samples, hashes, events=clear_messages(capture), proxy_timing=True)
    return dict(proof, mtls=tls_report, certificados_publicos_pem_sha256=certs, script_proxy_sha256=digest(proxy_script),
                perfil_sip_sha256=digest(config), **modules, ng_sessoes_iniciais=0, ng_sessoes_finais=0,
                descartes_captura_kernel=0, captura_opcoes=opts, captura_buffer_kib=16384, captura_espera_final_s=delay,
                fontes_sha256=hashes, pcap_sha256=digest(capture))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("runtime", "inputs", "evidencias"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--chamadas", type=int, choices=range(1, 26), metavar="1-25", required=True)
    parser.add_argument("--lightsail-local", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    private = Path(os.environ.get("RUNTIME_DIRECTORY", "")).resolve(strict=True)
    if (private.parent != Path("/run") or not re.fullmatch(r"luminor-perf-generator-[0-9a-f]{12}", private.name)
            or private.stat().st_uid != os.geteuid() or private.stat().st_mode & 0o077):
        parser.error("O executor requer o RuntimeDirectory privado da unidade de bancada")
    platform, cpus = (lightsail_profile(), ((0,), (1,))) if args.lightsail_local else ({}, NATIVE_CPUS)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    target = out / "piloto.json"
    proof = dict(platform, transporte="tls", conexao_sipp="t1", modo="mTLS Bridge PCMA/RTP userspace",
                 chamadas=args.chamadas, caps_configurados=args.chamadas, cpus_sbc=cpus[0], cpus_gerador=cpus[1],
                 inicio_utc=datetime.now(timezone.utc).isoformat(), status="EM_ANDAMENTO",
                 p99_interno_ms=None, motivo_p99_interno="Os pontos SIP claros estão nos proxies do gerador")
    save(target, proof)
    try:
        runtime, hashes = setup(args.runtime, args.inputs.resolve(strict=True))
        baseline = json.loads((ROOT / "lab/performance/evidence/sip-tcp-lightsail.json").read_bytes())
        proof.update(runtime_identity(hashes, baseline["sha256_runtime_pareado"]))
        proof["compilador_templates_sha256_lf"] = verify_compiler()
        proof["fixtures_tls_sha256_lf"] = verify_tls_fixtures()
        os.chdir(out)
        with tempfile.TemporaryDirectory(prefix="mtls-", dir=private) as temp:
            proof.update(run(runtime, args.chamadas, cpus, Path(temp)))
        proof["status"] = "PASS_EXPLORATORIO"
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, subprocess.SubprocessError) as error:
        save(target, dict(proof, status="INVALIDO", motivo=str(error)))
        raise
    save(target, proof)


if __name__ == "__main__":
    main()
