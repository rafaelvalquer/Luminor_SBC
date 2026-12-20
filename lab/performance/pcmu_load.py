"""Meça coortes de pass-through dos codecs no runtime pareado isolado."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from bridge_internal_latency import analyze as routing_latency
from hold_plan import SIPP_FD_HEADROOM, SIPP_SELECT_FDS
from hold_sip import SBC, UAC, UAS, joint_window, verify
from opus_passthrough import CLOCK as OPUS_CLOCK, verify_opus_audio
from pcmu_passthrough import FRAMES, PROFILES, SECONDS, prepare, specifications, verify_g722_audio, verify_opus_sdp
from rc2_direction_probe import lightsail_profile
from rc2_report import rows, sdp_ports
from rc2_routed_media import Stream, media_packets, verify_audio
from routed_resource import available_kib, effective_memory_limit
from rc2_runner import (CHOICES, NATIVE_CPUS, RYZEN_CPUS, configure, digest, exchange,
                        render_rtp_uas, run_processes, ryzen_profile, save, setup, statistics)

VARIANT = "reference"
CODECS = ("PCMU", "G722", "G729", "OPUS")
MAX_CALLS = (SIPP_SELECT_FDS - SIPP_FD_HEADROOM) // 2
OPUS_TASK_HEADROOM = 160  # RTPengine medido com 136 threads, mais processos auxiliares.
MAX_OPUS_CALLS = (512 - OPUS_TASK_HEADROOM) // 2
MAX_NATIVE_CALLS = 150
WINDOW_SECONDS = 2
INGRESS = {(UAC, SBC): UAC, (SBC, UAS): UAC, (UAS, SBC): UAS, (SBC, UAC): UAS}


def configure_pilot(out, runtime, codec, g729_fixtures=None):
    config = configure(out, runtime / "modules", VARIANT, "PCMU")
    original = config.read_text(encoding="utf8")
    anchor = " codec-mask-PCMU codec-transcode-G729"
    if anchor not in original:
        raise ValueError("Regra de seleção de codecs inesperada no perfil pareado")
    config.write_text(original.replace(anchor, ""), encoding="utf8")
    # Retire a fixture provisória criada pelo configurador RC.2.
    (out / "uac.xml").unlink()
    prepare(out, codec, g729_fixtures)
    if codec == "OPUS":
        for endpoint in ("uac", "uas"):
            scenario = out / f"{endpoint}.xml"
            template = scenario.read_text(encoding="utf8")
            if template.count("[media_port]") != 1:
                raise ValueError("Fixture Opus sem uma porta de mídia única no SDP")
            scenario.write_text(template.replace("[media_port]", "[auto_media_port]"), encoding="utf8")
    uas = out / "uas.xml"
    uas.write_text(render_rtp_uas(uas.read_text(encoding="utf8")), encoding="utf8")
    return config


def confirm_ng(reply, transcoders, count):
    calls = reply.get("calls")
    if (reply.get("result") != "ok" or not isinstance(calls, list)
            or any(not isinstance(dialog, str) or not dialog for dialog in calls)
            or len(set(calls)) != count or len(calls) != count or transcoders not in ([], {})):
        raise ValueError(f"NG não confirmou {count} sessões distintas e zero transcoders")


def inspect_capture(capture, calls, sources, sampled_ns, codec="PCMU"):
    # Use o mesmo tick de captura em loopback do comparador RC.2.
    # O validador mantém a exigência de monotonicidade dentro de cada diálogo.
    sip = joint_window(verify(capture, calls, WINDOW_SECONDS, capture_skew_ns=1000),
                       verify(capture, calls, WINDOW_SECONDS, "uas", capture_skew_ns=1000), WINDOW_SECONDS)
    pt = PROFILES[codec][0]
    ports = sdp_ports(capture, pt, calls, egress_pt=pt)
    if codec == "OPUS":
        verify_opus_sdp(capture)
    direct = f"udp && ip.addr == {UAC} && ip.addr == {UAS}"
    if next(rows(capture, direct, ("frame.number",)), None) is not None:
        raise ValueError("UDP direto entre endpoints fora do caminho ancorado")
    # O playback de quatro segundos termina antes do BYE da fixture SIPp.
    first_ns = max(sip["plateau_start_ns"], sampled_ns)
    last_ns = first_ns + WINDOW_SECONDS * 1_000_000_000
    if last_ns > sip["plateau_end_ns"]:
        raise ValueError("A janela de mídia extrapola o patamar SIP")
    sip.update(window_start_ns=first_ns, window_end_ns=last_ns)
    specs = specifications(codec)
    hashes = {host: digest(path) for host, path in sources.items()}
    if hashes[UAC] == hashes[UAS]:
        raise ValueError(f"As duas fontes {codec} precisam ser distintas")
    streams = {pair: {} for pair in ports}
    extents = {}
    with capture.open("rb", buffering=1024 * 1024) as stream:
        for arrival, pair, key, seq, ts, ssrc, media in media_packets(stream, specs, ports, ethernet=True):
            if key not in streams[pair]:
                streams[pair][key] = Stream(seq, ts, ssrc, FRAMES,
                                            clock_rate=OPUS_CLOCK if codec == "OPUS" else 8000)
                extents[pair, key] = [arrival, arrival]
            extents[pair, key][1] = arrival
            streams[pair][key].add(seq, ts, ssrc, media, arrival, first_ns <= arrival < last_ns)
    result = {}
    for pair, declared in ports.items():
        if set(streams[pair]) != declared:
            raise ValueError(f"Portas RTP capturadas divergem do SDP em {pair}")
        reports = []
        for key, stream in sorted(streams[pair].items()):
            start, end = extents[pair, key]
            if not start < sampled_ns < end:
                raise ValueError(f"Snapshot NG está fora do fluxo RTP {pair} {key}")
            proof = stream.finish((first_ns, last_ns))
            if proof["payload_sha256"] != hashes[INGRESS[pair]]:
                raise ValueError(f"Payload {codec} diverge da fonte em {pair} {key}")
            reports.append({**proof, "portas": key})
        result[specs[pair].name] = reports
    with capture.open("rb", buffering=1024 * 1024) as stream:
        latency = routing_latency(stream, calls, ng_port=CHOICES[VARIANT][1])
    return {"sip": sip, "rtp": result, "fontes_sha256": hashes, "latencia_interna": latency,
            "meta_p99_atendida": latency["latency_ms"]["ingress_to_egress"]["p99"] <= 5,
            "pcap_sha256": digest(capture)}


class LoadProbe:
    def __init__(self, calls):
        self.calls = calls
        self.sampled_ns = None

    def sample_call(self, port):
        # Aguarde a rampa de um segundo antes de consultar as sessões durante a mídia.
        time.sleep(1.4)
        reply = exchange({"command": "list", "limit": self.calls + 1}, port=port)
        transcoders = statistics(port)
        self.sampled_ns = time.time_ns()
        save(Path("ng-active.json"), {"sessoes": reply, "transcoders": transcoders,
                                      "captured_ns": self.sampled_ns})
        confirm_ng(reply, transcoders, self.calls)

    def validate(self, capture, codec, stats, uac_source, uas_source):
        confirm_ng({"result": "ok", "calls": []}, stats, 0)
        return inspect_capture(capture, self.calls, {UAC: uac_source, UAS: uas_source}, self.sampled_ns, codec)


def run(out, runtime, inputs, calls, cpus, codec):
    library = inputs / VARIANT / "lib/libbcg729.so.0"
    g729_fixtures = None
    if codec == "G729":
        from make_g729_tones import prepare as prepare_g729_tones

        g729_fixtures = out / "fixtures-g729"
        prepare_g729_tones(library, g729_fixtures)
    config = configure_pilot(out, runtime, codec, g729_fixtures)
    _, _, suffix = PROFILES[codec]
    sources = {UAC: out / f"uac.{suffix}", UAS: out / f"uas.{suffix}"}
    specs = specifications(codec)
    for pair in ((UAC, SBC), (UAS, SBC)):
        if codec == "G722":
            verify_g722_audio(sources[pair[0]], specs[pair])
        elif codec == "OPUS":
            verify_opus_audio(sources[pair[0]], specs[pair], FRAMES)
        else:
            verify_audio(sources[pair[0]], specs[pair], SECONDS)
    env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
    env["LD_LIBRARY_PATH"] = f"{runtime}/lib:{runtime}/modules"
    engine = runtime / "bin/rtpengine"
    sip = runtime / "bin/opensips"
    with (out / "parser.log").open("xb") as log:
        subprocess.run([str(sip), "-C", "-f", str(config)], env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    old = Path.cwd()
    os.chdir(out)
    try:
        return run_processes(engine, sip, library, config, env,
                             codec, VARIANT, sources[UAC], sources[UAS], calls, calls, cpus,
                             direction_probe=LoadProbe(calls))
    finally:
        os.chdir(old)


def effective_pids_limit(group, root):
    current = root / group.lstrip("/")
    limits = []
    while current.is_relative_to(root):
        try:
            configured = (current / "pids.max").read_text(encoding="ascii").strip()
        except FileNotFoundError:
            if current == root:
                break
            raise
        if configured != "max":
            limits.append(int(configured))
        if current == root:
            break
        current = current.parent
    if not limits:
        raise ValueError("Limite efetivo de tarefas do cgroup indisponível")
    return min(limits)


def verify_native_expansion(calls, group, memory, pids, file_limit, ram_kib, disk_bytes):
    mib = 1024 * 1024
    if not re.fullmatch(r".*/luminor-perf-generator-[a-f0-9]{12}[.]service", group):
        raise ValueError("Expansão nativa exige a unidade transitória reservada")
    if not 768 * mib <= memory <= 1024 * mib or not 256 <= pids <= 512:
        raise ValueError("Orçamento de RAM ou tarefas inválido para expansão nativa")
    expected = (calls // 4 + 16) * mib
    if file_limit != expected or ram_kib < 1024 * 1024 or disk_bytes < 2048 * mib:
        raise ValueError("Orçamento de captura ou reserva do host insuficiente para expansão nativa")


def guard_native_expansion(calls, destination):
    groups = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
    group, = [line[3:] for line in groups if line.startswith("0::/")]
    import resource

    root = Path("/sys/fs/cgroup")
    verify_native_expansion(calls, group, effective_memory_limit(group, root),
                            effective_pids_limit(group, root),
                            resource.getrlimit(resource.RLIMIT_FSIZE)[0], available_kib(),
                            shutil.disk_usage(destination.parent).free)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--chamadas", type=int, required=True, metavar="2-496")
    parser.add_argument("--codec", choices=CODECS, default="PCMU")
    platform = parser.add_mutually_exclusive_group()
    platform.add_argument("--lightsail-local", action="store_true")
    platform.add_argument("--docker-ryzen", action="store_true")
    args = parser.parse_args()
    max_calls = MAX_NATIVE_CALLS
    expanded_native = not args.docker_ryzen and not args.lightsail_local and args.chamadas > MAX_NATIVE_CALLS
    if args.docker_ryzen or expanded_native:
        max_calls = MAX_OPUS_CALLS if args.codec == "OPUS" else MAX_CALLS
    if not 2 <= args.chamadas <= max_calls:
        parser.error(f"--chamadas exige de 2 a {max_calls} para {args.codec}")
    if expanded_native:
        try:
            guard_native_expansion(args.chamadas, args.evidencias.resolve())
        except (OSError, ValueError) as error:
            parser.error(str(error))
    if args.codec == "OPUS":
        try:
            groups = Path("/proc/self/cgroup").read_text(encoding="ascii").splitlines()
            group, = [line[3:] for line in groups if line.startswith("0::/")]
            limit = effective_pids_limit(group, Path("/sys/fs/cgroup"))
            if limit < 2 * args.chamadas + OPUS_TASK_HEADROOM:
                raise ValueError("Limite de tarefas insuficiente para a coorte Opus")
        except (OSError, ValueError) as error:
            parser.error(str(error))
    os.umask(0o077)
    profile, cpus = {}, NATIVE_CPUS
    if args.lightsail_local:
        profile, cpus = lightsail_profile(), ((0,), (1,))
    elif args.docker_ryzen:
        profile, cpus = ryzen_profile(), RYZEN_CPUS
    inputs = args.inputs.resolve(strict=True)
    runtime, hashes = setup(args.runtime, inputs, docker_ryzen=args.docker_ryzen)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    result = {**profile, "codec": args.codec, "pt": PROFILES[args.codec][0], "modo": "bridge-userspace",
              "runtime_sha256": hashes, "core": "9ce3c1744d85bc00feae68e2681fae94373be468",
              "chamadas": args.chamadas, "caps_configurados": args.chamadas, "midia_s": SECONDS,
              "status": "EM_ANDAMENTO", "inicio_utc": datetime.now(timezone.utc).isoformat(),
              "cpus_sbc": cpus[0], "cpus_gerador": cpus[1]}
    target = out / "piloto.json"
    save(target, result)
    try:
        result.update(run(out, runtime, inputs, args.chamadas, cpus, args.codec), status="PASS_EXPLORATORIO")
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        result.update(status="INVALIDO", motivo=str(error))
        save(target, result)
        raise
    save(target, result)


if __name__ == "__main__":
    main()
