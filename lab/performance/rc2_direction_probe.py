"""Piloto funcional RC.2 com uma chamada e quatro segundos de áudio em um sentido."""
import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import os
import re
import subprocess
import time

from hold_sip import SBC, UAC, UAS, joint_window, verify
from rc2_report import CODECS, FRAMES, OUTPUT, rows, validate_stream
from rc2_routed_media import legs, media_packets, verify_audio
from rc2_runner import (CHOICES, NATIVE_CPUS, RYZEN_CPUS, check_network, digest, exchange,
                        round_run, ryzen_profile, save, setup)


def render_direction(xml, transmitting):
    if xml.count("a=sendrecv") != 1 or xml.count('exec rtp_stream="') != 1:
        raise ValueError("Template SIPp sem direção ou emissor único")
    xml = xml.replace("a=sendrecv", "a=sendonly" if transmitting else "a=recvonly")
    if not transmitting:
        xml, count = re.subn(r' *<nop><action><exec rtp_stream="[^"]+"/></action></nop>\n', '', xml)
        if count != 1:
            raise ValueError("Ação de reprodução SIPp inesperada")
    return xml


def parse_sdp(body, sender, codec, direction):
    lines = body.splitlines()
    media = [i for i, line in enumerate(lines) if line.startswith("m=")]
    if len(media) != 1:
        raise ValueError("SDP deve anunciar uma seção de áudio")
    index, = media
    pt = 18 if codec == "G729" else CODECS[codec]
    words = lines[index].split()
    if (len(words) != 4 or words[0] != "m=audio" or words[2:] != ["RTP/AVP", str(pt)]
            or not words[1].isdecimal() or not 1 <= int(words[1]) < 65535):
        raise ValueError(f"Formato ou porta SDP inválidos para {codec}: {lines[index]}")
    session, audio = lines[:index], lines[index+1:]
    connections = [line for line in audio if line.startswith("c=")] or [line for line in session if line.startswith("c=")]
    if connections != [f"c=IN IP4 {sender}"]:
        raise ValueError(f"Endereço SDP inesperado de {sender}")
    directions = {"a=sendrecv", "a=sendonly", "a=recvonly", "a=inactive"}
    effective = [line for line in audio if line in directions] or [line for line in session if line in directions]
    if effective != [f"a={direction}"]:
        raise ValueError(f"SDP de {sender} exige {direction}, recebeu {effective}")
    maps = [line.lower() for line in audio if line.lower().startswith("a=rtpmap:")]
    if maps and maps != [f"a=rtpmap:{pt} {codec.lower()}/8000"]:
        raise ValueError(f"rtpmap incompatível com {codec}")
    return int(words[1])


def negotiation(capture, codec, encoder):
    fields = ("ip.src", "ip.dst", "sip.Method", "sip.Status-Code", "sip.Call-ID", "udp.payload")
    query = 'sdp && sip.CSeq.method == "INVITE" && (sip.Method == "INVITE" || sip.Status-Code == 200)'
    messages = {}
    offers = {(UAC, SBC), (SBC, UAS)}
    pairs = offers | {(SBC, UAC), (UAS, SBC)}
    for src, dst, method, status, dialog, raw in rows(capture, query, fields):
        pair = (src, dst)
        offer = pair in offers
        if pair not in pairs or (method, status) != (("INVITE", "") if offer else ("", "200")) or not dialog:
            raise ValueError("Mensagem SDP incompatível com a topologia")
        body = bytes.fromhex(raw.replace(":", "")).split(b"\r\n\r\n", 1)[-1].decode("ascii")
        direction = "sendonly" if offer == encoder else "recvonly"
        leg_codec = codec if UAC in pair else "G729"
        port = parse_sdp(body, src, leg_codec, direction)
        record = {"call_id": dialog, "codec": leg_codec, "direcao": direction, "porta": port}
        if messages.setdefault(pair, record) != record:
            raise ValueError("SDP divergiu na retransmissão")
    if messages.keys() != pairs or any(messages[p]["call_id"] != messages[p[::-1]]["call_id"] for p in offers):
        raise ValueError("Oferta e resposta incompletas por diálogo")
    ports = {p: {(v["porta"], messages[p[::-1]]["porta"])} for p, v in messages.items()}
    return messages, ports


def check_chains(stats, codec, encoder):
    forward, reverse = f"{codec}/8000 -> G729/8000", f"G729/8000 -> {codec}/8000"
    active = forward if encoder else reverse
    seen = set()
    for row in stats:
        name = row["chain"]
        if name not in (forward, reverse) or name in seen:
            raise ValueError("Cadeia NG duplicada ou desconhecida")
        seen.add(name)
        packets = FRAMES if name == active else 0
        expected = (0, packets, packets * (160 if name == forward else 20), packets * 160)
        if tuple(row[k] for k in ("num", "packets", "bytes", "samples")) != expected:
            raise ValueError(f"Contadores NG incompatíveis com a direção: {row}")
    if active not in seen:
        raise ValueError(f"Cadeia NG ativa ausente: {active}")


def query_streams(query):
    return {stream["local port"]: stream["stats"]["packets"]
            for tag in query.get("tags", {}).values() for media in tag.get("medias", [])
            for stream in media.get("streams", []) if "RTP" in stream.get("flags", [])}


@dataclass
class DirectionProbe:
    encoder: bool

    def configure_endpoints(self, cwd):
        for name, transmitting in (("uac", self.encoder), ("uas", not self.encoder)):
            path = cwd / f"{name}.xml"
            path.write_text(render_direction(path.read_text(encoding="utf-8"), transmitting), encoding="utf-8")

    def sample_call(self, ng):
        deadline = time.monotonic() + 4
        self.ng_call = None
        self.ng_query = {}
        while time.monotonic() < deadline:
            reply = exchange({"command": "list", "limit": 2}, port=ng)
            calls = reply.get("calls", [])
            if reply.get("result") != "ok" or len(calls) > 1:
                raise ValueError("Instância NG não está isolada para uma chamada")
            if calls:
                self.ng_call, = calls
                self.ng_query = exchange({"command": "query", "call-id": self.ng_call}, port=ng)
                streams = query_streams(self.ng_query)
                if len(streams) == 2 and max(streams.values()) > 0:
                    break
            time.sleep(.08)
        save(Path("ng-active.json"), {"call_id": self.ng_call, "query": self.ng_query})

    def validate(self, capture, codec, stats, g711, g729):
        uac = verify(capture, 1, 2, include_extents=True)
        uas = verify(capture, 1, 2, "uas", include_extents=True)
        sip = joint_window(uac, uas, 2)
        messages, ports = negotiation(capture, codec, self.encoder)
        if any(messages[pair]["call_id"] not in report["establishment_extents"]["call_ids"]
               for pair, report in (((UAC, SBC), uac), ((UAS, SBC), uas))):
            raise ValueError("Call-ID do SDP diverge da transação SIP")
        source, target = (UAC, UAS) if self.encoder else (UAS, UAC)
        active = {(source, SBC), (SBC, target)}
        active_port, silent_port = (messages[(SBC, host)]["porta"] for host in (source, target))
        streams = query_streams(self.ng_query)
        if (not self.ng_call or self.ng_query.get("result") != "ok"
                or set(streams) != {active_port, silent_port} or streams[active_port] <= 0 or streams[silent_port] != 0):
            raise ValueError("Amostra NG da chamada diverge das portas e do sentido negociados")
        direct = f"udp && ((ip.src == {UAC} && ip.dst == {UAS}) || (ip.src == {UAS} && ip.dst == {UAC}))"
        if next(rows(capture, direct, ("frame.number",)), None) is not None:
            raise ValueError("UDP direto entre endpoints fora do caminho ancorado")
        specs = legs(codec)
        frames = {p: [] for p in specs}
        with capture.open("rb") as pcap:
            for arrival, pair, _, seq, ts, ssrc, media in media_packets(pcap, specs, ports, ethernet=True):
                if pair not in active:
                    raise ValueError(f"RTP indevido no sentido silencioso: {pair}")
                frames[pair].append((arrival, seq, ts, ssrc, media))
        result = {spec.name: {"pacotes": 0} for spec in specs.values()}
        for pair in sorted(active):
            spec, stream = specs[pair], frames[pair]
            golden = OUTPUT[codec][1 if self.encoder else 0] if spec.output else digest(g711 if self.encoder else g729)
            jitter = validate_stream(stream, spec.payload_bytes, golden)
            if (any((b[1]-a[1]) % 65536 != 1 for a, b in zip(stream, stream[1:]))
                    or stream[0][0] > sip["window_start_ns"] or stream[-1][0] < sip["window_end_ns"]):
                raise ValueError(f"RTP reordenado ou sem cobertura da janela SIP em {spec.name}")
            result[spec.name] = {"pacotes": len(stream), "pt": spec.pt, "audio_sha256": golden, "jitter_max_ms": jitter}
            if spec.output:
                audio = capture.with_name("destino.raw")
                audio.write_bytes(b"".join(frame[-1] for frame in stream))
                good, total = verify_audio(audio, spec, 4)
                result[spec.name].update(tom_hz=spec.tone, janelas_tom=good, janelas_total=total)
        check_chains(stats, codec, self.encoder)
        return {"sip": sip, "sdp": {f"{a}>{b}": msg for (a,b), msg in messages.items()},
                "rtp": result, "ng_call": self.ng_call, "pcap_sha256": digest(capture)}


def lightsail_profile():
    namespace = check_network(False)
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"]).strip():
            raise ValueError("Namespace Lightsail do piloto tem rota padrão")
    if os.sched_getaffinity(0) != {0, 1}:
        raise ValueError("O piloto Lightsail exige afinidade às duas vCPUs 0 e 1")
    return {"ambiente": "lightsail_local", "namespace_rede": namespace}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--codec", choices=CODECS, default="PCMA")
    parser.add_argument("--sentido", choices=("encoder", "decoder"), required=True)
    parser.add_argument("--engine", choices=CHOICES, default="optimized")
    machine = parser.add_mutually_exclusive_group()
    machine.add_argument("--docker-ryzen", action="store_true")
    machine.add_argument("--lightsail-local", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    inputs = args.inputs.resolve(strict=True)
    platform = ryzen_profile() if args.docker_ryzen else {}
    cpus = RYZEN_CPUS if args.docker_ryzen else NATIVE_CPUS
    if args.lightsail_local:
        platform = lightsail_profile()
        cpus = ((0,), (1,))
    runtime, binaries = setup(args.runtime, inputs, docker_ryzen=args.docker_ryzen)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    result = {**platform, "codec": args.codec, "sentido_g729": args.sentido, "engine": args.engine,
              "core": "9ce3c1744d85bc00feae68e2681fae94373be468",
              "runtime_sha256": binaries, "chamadas": 1, "midia_s": 4, "status": "EM_ANDAMENTO",
              "inicio_utc": datetime.now(timezone.utc).isoformat(), "cpus_sbc": cpus[0], "cpus_gerador": cpus[1]}
    target = out/"piloto.json"
    save(target, result)
    try:
        result.update(round_run(out, runtime, inputs, args.codec, args.engine, 1, 1, cpus,
                                direction_probe=DirectionProbe(args.sentido == "encoder")), status="PASS_FUNCIONAL")
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as error:
        result.update(status="INVALIDO", motivo=str(error))
        save(target, result)
        raise
    save(target, result)


if __name__ == "__main__":
    main()
