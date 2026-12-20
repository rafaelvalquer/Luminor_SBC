"""Execute Bridge PCMA com SIP/TCP no namespace isolado e no runtime pareado da bancada."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import sys
import time

from bridge_internal_latency import NG_PORT
from hold_rtp import generate
from hold_sip import SBC, UAC, UAS
from rc2_direction_probe import lightsail_profile
from rc2_runner import (NATIVE_CPUS, PROBE, ROOT, RYZEN_CPUS, cpu_list, digest, exchange, ready,
                        ryzen_profile, save, setup, sipp, start, statistics)
from standard_transcoding_load import CohortProbe
from transport_cohort_proof import inspect


COMPILER_INPUTS = ("compile-trunks.py", "render_routing_numbers_v2.py", "routing_numbers_v2.py", "routing_plan_v2.py",
                   "routing_v2_egress_policies.py", "simulate_routing_numbers_v2.py", "templates/p0.cfg",
                   "templates/p1-trunks.example.json")
COMPILER_SHA256 = "38cf78125187ba592380e1e2c444d3e38b47dec2f5fb9442f1e9137276798c67"


def verify_compiler():
    # O checkout Windows e o bundle Debian podem usar finais de linha diferentes.
    aggregate = sha256()
    for name in COMPILER_INPUTS:
        contents = (ROOT / "engines/opensips" / name).read_bytes().replace(b"\r\n", b"\n")
        aggregate.update(name.encode() + b"\x00" + sha256(contents).digest())
    if aggregate.hexdigest() != COMPILER_SHA256:
        raise ValueError("Compilador ou templates diferem dos materiais da bancada TCP")
    return aggregate.hexdigest()


def runtime_identity(hashes, baseline):
    for binary in ("bin/opensips", "bin/rtpengine"):
        if hashes[binary] != baseline[binary]:
            raise ValueError(f"O binário {binary} diverge do pareamento TCP")
    return {"runtime_sha256": hashes, "exemplo_tcp_funcional_sha256": baseline["opensips-example.cfg"],
            "exemplo_bancada_sha256": hashes["opensips-example.cfg"]}


def elf_global_objects(binary, wanted):
    """Encontre os exports em ELF64 x86-64 quando a imagem da bancada não fornece readelf."""
    header = struct.Struct("<16sHHIQQQIHHHHHH")
    section = struct.Struct("<IIQQQQIIQQ")
    symbol = struct.Struct("<IBBHQQ")
    names = {name.encode("ascii") + b"\0": name for name in wanted}
    found = set()
    with binary.open("rb") as source:
        size = os.fstat(source.fileno()).st_size
        remaining = 32 * 1024**2  # Orçamento total de leitura, inclusive tabelas referidas mais de uma vez.

        def read(offset, length):
            nonlocal remaining
            if offset < 0 or length > remaining or offset + length > size:
                raise ValueError("Tabela ELF fora do arquivo ou do orçamento de leitura")
            source.seek(offset)
            data = source.read(length)
            if len(data) != length:
                raise ValueError("Tabela ELF truncada")
            remaining -= length
            return data

        ident, kind, machine, version, _, _, shoff, _, ehsize, _, _, shentsize, count, _ = header.unpack(
            read(0, header.size))
        if (ident[:7] != b"\x7fELF\x02\x01\x01" or kind not in (2, 3) or machine != 62 or version != 1
                or ehsize != header.size or shentsize != section.size or not 1 <= count <= 4096 or shoff < ehsize):
            raise ValueError("Cabeçalho ELF64 little-endian x86-64 incompatível")
        sections = list(section.iter_unpack(read(shoff, count * shentsize)))
        for _, typ, _, _, offset, length, link, _, _, entsize in sections:
            if typ not in (2, 11):  # SHT_SYMTAB ou SHT_DYNSYM.
                continue
            if entsize != symbol.size or not length or length % entsize or not 0 < link < count:
                raise ValueError("Tabela de símbolos ELF inválida")
            strings = sections[link]
            if strings[1] != 3:  # SHT_STRTAB.
                raise ValueError("Seção ELF referenciada não é uma tabela de strings")
            labels = read(strings[4], strings[5])
            if not labels.startswith(b"\0") or not labels.endswith(b"\0"):
                raise ValueError("Tabela de strings ELF inválida")
            for name_offset, info, _, index, address, obj_size in symbol.iter_unpack(read(offset, length)):
                if name_offset >= len(labels):
                    raise ValueError("Nome de símbolo fora da tabela de strings ELF")
                if info != 0x11 or not obj_size or not 0 < index < count:  # STB_GLOBAL | STT_OBJECT.
                    continue
                owner = sections[index]
                if (owner[1] == 0 or not owner[2] & 2 or address < owner[3]
                        or address + obj_size > owner[3] + owner[5]):
                    continue
                if owner[1] != 8 and owner[4] + owner[5] > size:  # SHT_NOBITS não ocupa bytes no ELF.
                    raise ValueError("Seção de objeto ELF fora do arquivo")
                for label, name in names.items():
                    if labels.startswith(label, name_offset):
                        found.add(name)
    return found


def global_objects(binary, wanted):
    try:
        table = subprocess.check_output(["readelf", "-Ws", str(binary)], text=True, env=dict(os.environ, LC_ALL="C"))
    except FileNotFoundError:
        return elf_global_objects(binary, wanted), "python_elf64_le_x86_64"
    symbols = set()
    for line in table.splitlines():
        fields = line.split()
        if (len(fields) == 8 and fields[3:5] == ["OBJECT", "GLOBAL"] and fields[6].isdigit()
                and int(fields[6]) > 0 and fields[2].isdigit() and int(fields[2]) > 0):
            symbols.add(fields[7])
    return symbols, "readelf_-Ws"


def module_evidence(runtime, names):
    dynamic, builtin = {}, {}
    for name in names:
        path = runtime / "modules" / name
        try:
            dynamic[name] = digest(path)
        except FileNotFoundError:
            if name not in ("proto_tcp.so", "proto_udp.so") or path.is_symlink():
                raise
            builtin[name] = name.removesuffix(".so") + "_exports"

    linked = {}
    if builtin:
        binary = runtime / "bin/opensips"
        symbols, method = global_objects(binary, builtin.values())
        binary_hash = digest(binary)
        for name, symbol in builtin.items():
            if symbol not in symbols:
                raise ValueError(f"Módulo {name} ausente e sem definição global {symbol} no OpenSIPS")
            linked[name] = {"elf": "bin/opensips", "elf_sha256": binary_hash, "simbolo": symbol, "metodo": method}
    return {"modulos_sha256": dynamic, "modulos_embutidos": linked}


def prepare(runtime):
    profile = json.loads((ROOT / "engines/opensips/templates/p1-trunks.example.json").read_bytes())
    profile["trunks"] = [dict(t, transport="tcp") for t in profile["trunks"] if t["id"] in ("pbx", "operator_a")]
    profile["routes"] = [profile["routes"][0]]
    save(Path("profile.json"), profile)
    config = Path("opensips.cfg").resolve()
    subprocess.run([sys.executable, "-B", str(ROOT / "engines/opensips/compile-trunks.py"), "profile.json",
                    "--out", str(config)], check=True)
    contents = config.read_text()
    if f"socket=tcp:{SBC}:5060" not in contents.splitlines() or 'loadmodule "proto_tcp.so"' not in contents.splitlines():
        raise ValueError("Perfil compilado não habilitou SIP/TCP no SBC")
    modules = runtime / "modules"
    config.write_text(f'mpath="{modules}/"\n' + contents)
    artifacts = module_evidence(runtime, re.findall(r'^loadmodule "([^"]+)"$', contents, re.M))
    for side in ("uas", "uac"):
        shutil.copyfile(ROOT / f"lab/sipp/p0-{side}.xml", f"{side}.xml")
    generate(4)
    hashes = {UAC: digest(Path("uac.alaw")), UAS: digest(Path("uas.alaw"))}
    if len(set(hashes.values())) != 2:
        raise ValueError("As duas fontes de áudio precisam ser distintas")
    return config, hashes, artifacts


def listens(address):
    lines = subprocess.check_output(["ss", "-H", "-lnt"], text=True).splitlines()
    return any(line.split()[3] == f"{address}:5060" for line in lines)


def idle():
    listing = exchange({"command": "list", "limit": 51}, port=NG_PORT)
    if listing.get("result") != "ok" or listing.get("calls") != [] or statistics(NG_PORT) not in ({}, []):
        raise ValueError("SBC tem sessões NG ou conversores residuais")


def capture_profile(calls):
    # A captura imediata reduz a espera por blocos parciais nas sondas pequenas.
    if calls <= 10:
        return ["--immediate-mode", "-U"], .25
    return [], 2.0


def run(runtime, calls, cpus):
    config, hashes, modules = prepare(runtime)
    env = {k: v for k, v in os.environ.items() if not k.startswith("LD_")}
    env.update(LD_LIBRARY_PATH=f"{runtime}/lib:{runtime}/modules", LC_ALL="C")
    opensips = str(runtime / "bin/opensips")
    with Path("parser.log").open("xb") as log:
        subprocess.run([opensips, "-C", "-f", str(config)], stdout=log, stderr=subprocess.STDOUT, env=env, check=True)
    engine = ["taskset", "-c", cpu_list(cpus[0])]
    generator = ["taskset", "-c", cpu_list(cpus[1])]
    probe = CohortProbe("PCMA", calls)
    capture = Path("call.pcap")
    with ExitStack() as cleanup:
        media = start(cleanup, [*engine, str(runtime / "bin/rtpengine"), "--config-file=none", "--foreground",
                      "--log-stderr", f"--interface={SBC}", f"--listen-ng=127.0.0.1:{NG_PORT}", "--table=-1",
                      "--delete-delay=0", "--port-min=30000", f"--port-max={30000+max(100,4*calls+16)-1}"],
                      Path("rtpengine.log"), env)
        PROBE["ping"](NG_PORT, media)
        idle()
        sip = start(cleanup, [*engine, opensips, "-F", "-P", str(Path("opensips.pid").resolve()), "-f", str(config)],
                    Path("opensips.log"), env)
        ready(sip, lambda: listens(SBC))
        trace = Path("tcpdump.log")
        capture_options, flush_delay = capture_profile(calls)
        cap = start(cleanup, [*generator, "tcpdump", *capture_options, "-B", "16384", "-s", "0",
                              "-i", "lo", "-w", str(capture), "ip"], trace, env)
        ready(cap, lambda: "listening on" in trace.read_text())
        uas = start(cleanup, [*sipp(Path("uas.xml"), UAS, 22000, calls, cpus[1]), "-t", "t1"], Path("uas.log"), env)
        ready(uas, lambda: listens(UAS))
        uac = start(cleanup, [*sipp(Path("uac.xml"), UAC, 21000, calls, cpus[1]), "-t", "t1", f"{SBC}:5060",
                              "-r", str(calls), "-rp", "1000"], Path("uac.log"), env)
        probe.sample_call(NG_PORT)
        if uac.wait(timeout=27) or uas.wait(timeout=27):
            raise RuntimeError("O SIPp não completou a coorte nas duas pernas TCP")
        idle()
        if any(proc.poll() is not None for proc in (sip, media)):
            raise RuntimeError("Uma engine encerrou antes da drenagem")
        time.sleep(flush_delay)
        cap.send_signal(signal.SIGINT)
        if cap.wait(timeout=5) or "0 packets dropped by kernel" not in trace.read_text().splitlines():
            raise ValueError("Captura incompleta")
    proof = inspect(capture, calls, probe.samples, hashes)
    return dict(proof, ng_sessoes_iniciais=0, ng_sessoes_finais=0, pcap_sha256=digest(capture), fontes_sha256=hashes,
                captura_opcoes=capture_options, captura_buffer_kib=16384, captura_espera_final_s=flush_delay,
                **modules, perfil_sip_sha256=digest(config), descartes_captura_kernel=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("runtime", "inputs", "evidencias"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--chamadas", type=int, choices=range(1, 51), metavar="1-50", required=True)
    machine = parser.add_mutually_exclusive_group()
    machine.add_argument("--lightsail-local", action="store_true")
    machine.add_argument("--docker-ryzen", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    platform, cpus = {}, NATIVE_CPUS
    if args.lightsail_local:
        platform, cpus = lightsail_profile(), ((0,), (1,))
    elif args.docker_ryzen:
        platform, cpus = ryzen_profile(), RYZEN_CPUS
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    target = out / "piloto.json"
    proof = dict(platform, transporte="tcp", conexao_sipp="t1", modo="Bridge PCMA userspace",
                 chamadas=args.chamadas, caps_configurados=args.chamadas, cpus_sbc=cpus[0], cpus_gerador=cpus[1],
                 inicio_utc=datetime.now(timezone.utc).isoformat(), status="EM_ANDAMENTO")
    save(target, proof)
    try:
        runtime, hashes = setup(args.runtime, args.inputs.resolve(strict=True), docker_ryzen=args.docker_ryzen)
        baseline = json.loads((ROOT / "lab/performance/evidence/sip-tcp-lightsail.json").read_bytes())
        proof.update(runtime_identity(hashes, baseline["sha256_runtime_pareado"]))
        proof["compilador_templates_sha256_lf"] = verify_compiler()
        os.chdir(out)
        proof.update(run(runtime, args.chamadas, cpus))
        proof["meta_p99_atendida"] = proof["latencia_interna"]["ms"]["p99"] <= 5
        proof["status"] = "PASS_EXPLORATORIO" if proof["meta_p99_atendida"] else "FAIL_P99_INTERNO"
    except (OSError, ValueError, RuntimeError, KeyError, IndexError, subprocess.SubprocessError) as error:
        save(target, dict(proof, status="INVALIDO", motivo=str(error)))
        raise
    save(target, proof)


if __name__ == "__main__":
    main()
