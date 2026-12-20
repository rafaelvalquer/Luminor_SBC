"""Sonda Standard com uma chamada PCMA com PCMU, G.722 ou Opus em rede isolada."""
import argparse
from ctypes import byref, c_int, c_int16, c_ubyte
from datetime import datetime, timezone
from decimal import Decimal
from math import ceil
import os
from pathlib import Path
import re
import struct
import subprocess
import time

from hold_rtp import tone_frames
from hold_sip import SBC, UAC, UAS, joint_window, verify
from opus_passthrough import library, prepare_source as prepare_opus_source
from pcmu_passthrough import FRAMES, PROFILES, SECONDS, render_fixture, verify_g722_audio
from rc2_direction_probe import lightsail_profile, query_streams
from rc2_report import rows
from rc2_routed_media import MIN_TONE_FRACTION, TONE_WINDOW, Leg, Stream, tone_is_present, verify_audio
from rc2_runner import (LIBRARY, NATIVE_CPUS, ROOT, configure, digest, exchange, render_rtp_uas,
                        run_processes, save, setup)

VARIANT = "reference"
CALLEE_CODECS = ("PCMU", "G722", "OPUS")
PROTOCOLS = {codec: PROFILES[codec] for codec in CALLEE_CODECS} | {"PCMA": (8, 160, "alaw")}
WINDOW_SECONDS = 2
TONE = {UAC: 440, UAS: 880}


def codec_clock(codec):
    return 48_000 if codec == "OPUS" else 8000


def prepare_sources(cwd, callee_codec):
    sources = {}
    for endpoint, host, codec in (("uac", UAC, "PCMA"), ("uas", UAS, callee_codec)):
        template = (ROOT / "lab/sipp" / f"p0-{endpoint}.xml").read_text(encoding="utf8")
        if codec != "PCMA":
            template = render_fixture(template, endpoint, codec)
        if endpoint == "uas":
            template = render_rtp_uas(template)
        (cwd / f"{endpoint}.xml").write_text(template, encoding="utf8")
        output = cwd / f"{endpoint}.{PROTOCOLS[codec][2]}"
        tone = TONE[host]
        if codec == "PCMA":
            output.write_bytes(b"".join(tone_frames(tone)) * (SECONDS * 10))
        elif codec == "OPUS":
            prepare_opus_source(cwd, endpoint, tone, FRAMES, initial_timestamp=codec_clock(codec))
        else:
            args = ["ffmpeg", "-nostdin", "-v", "error"]
            if codec == "PCMU":
                args += ["-f", "alaw", "-ar", "8000", "-ac", "1", "-i", "pipe:0",
                         "-c:a", "pcm_mulaw", "-f", "mulaw", "pipe:1"]
                audio = b"".join(tone_frames(tone)) * (SECONDS * 10)
            else:
                args += ["-f", "lavfi", "-i", f"sine=frequency={tone}:sample_rate=16000:duration={SECONDS}",
                         "-ac", "1", "-c:a", "adpcm_g722", "-f", "g722", "pipe:1"]
                audio = None
            with output.open("xb") as sink:
                subprocess.run(args, input=audio, stdout=sink, check=True, timeout=10)
        if output.stat().st_size != FRAMES * PROTOCOLS[codec][1]:
            raise ValueError(f"Duração da fonte {codec} diverge do roteiro")
        sources[host] = output
    return sources


def configure_pair(cwd, runtime, callee_codec):
    config = configure(cwd, runtime / "modules", VARIANT, "PCMA")
    original = config.read_text(encoding="utf8")
    anchor = "codec-mask-PCMA codec-transcode-G729"
    if anchor not in original:
        raise ValueError("Regra de transcoding RC.2 ausente na configuração")
    target = callee_codec.lower() if callee_codec == "OPUS" else callee_codec
    config.write_text(original.replace(anchor, f"codec-mask-PCMA codec-transcode-{target}"), encoding="utf8")
    return config


def sdp_port(body, sender, codec):
    lines = body.splitlines()
    media = [i for i, line in enumerate(lines) if line.startswith("m=")]
    if len(media) != 1:
        raise ValueError("SDP Standard deve anunciar uma seção de áudio")
    index, = media
    pt = PROTOCOLS[codec][0]
    header = re.fullmatch(fr"m=audio (\d+) RTP/AVP {pt}", lines[index])
    if header is None or not 0 < int(header[1]) < 65535:
        raise ValueError(f"Formato ou porta SDP inesperado para {codec}: {lines[index]}")
    session, audio = lines[:index], lines[index + 1:]
    connections = [line for line in audio if line.startswith("c=")] or [
        line for line in session if line.startswith("c=")]
    if connections != [f"c=IN IP4 {sender}"]:
        raise ValueError(f"Endereço SDP inesperado de {sender}")
    directions = {"a=sendrecv", "a=recvonly", "a=sendonly", "a=inactive"}
    effective = [line for line in audio if line in directions] or [
        line for line in session if line in directions]
    # sendrecv é o padrão de SDP.
    if effective not in ([], ["a=sendrecv"]):
        raise ValueError(f"Direção SDP divergente de sendrecv: {effective}")
    mappings = [line.lower() for line in audio if line.lower().startswith("a=rtpmap:")]
    expected = f"a=rtpmap:{pt} {codec.lower()}/{codec_clock(codec)}"
    if codec == "OPUS":
        expected += "/2"
    if mappings != [expected] and (mappings or codec == "OPUS"):
        raise ValueError(f"rtpmap SDP incompatível com {codec}: {mappings}")
    return int(header[1])


def negotiated_dialogs(capture, callee_codec, uac, uas):
    fields = ("ip.src", "ip.dst", "sip.Method", "sip.Status-Code", "sip.Call-ID", "udp.payload")
    query = 'sdp && sip.CSeq.method == "INVITE" && (sip.Method == "INVITE" || sip.Status-Code == 200)'
    messages = {}
    offers = {(UAC, SBC), (SBC, UAS)}
    pairs = offers | {(SBC, UAC), (UAS, SBC)}
    dialogs = {UAC: uac["establishment_extents"]["call_ids"], UAS: uas["establishment_extents"]["call_ids"]}
    for src, dst, method, status, dialog, raw in rows(capture, query, fields):
        pair = (src, dst)
        if pair not in pairs or (method, status) != (("INVITE", "") if pair in offers else ("", "200")):
            raise ValueError("Mensagem SDP incompatível com a topologia")
        endpoint = UAC if UAC in pair else UAS
        if dialog not in dialogs[endpoint]:
            raise ValueError("Call-ID do SDP diverge da transação SIP")
        codec = "PCMA" if endpoint == UAC else callee_codec
        raw_message = bytes.fromhex(raw.replace(":", ""))
        body = raw_message.split(b"\r\n\r\n", 1)[1].decode("ascii")
        record = {"call_id": dialog, "codec": codec, "porta": sdp_port(body, src, codec)}
        if messages.setdefault(pair, {}).setdefault(dialog, record) != record:
            raise ValueError("SDP divergiu na retransmissão")
    if messages.keys() != pairs:
        raise ValueError("Oferta e resposta incompletas nas duas pernas")
    for pair, records in messages.items():
        endpoint = UAC if UAC in pair else UAS
        if set(records) != set(dialogs[endpoint]) or len({r["porta"] for r in records.values()}) != len(records):
            raise ValueError("SDP sem uma porta distinta por diálogo")
    return messages


def negotiation(capture, callee_codec, uac, uas):
    groups = negotiated_dialogs(capture, callee_codec, uac, uas)
    return {pair: next(iter(group.values())) for pair, group in groups.items()}


def read_frames(capture, descriptions):
    fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
    query = f"udp && ip.addr == {UAC} && ip.addr == {UAS}"
    if next(rows(capture, query, ("frame.number",)), None) is not None:
        raise ValueError("UDP direto entre endpoints fora do caminho ancorado")
    for arrival, src, dst, source, target, raw in rows(capture, "udp", fields):
        pair = src, dst
        if pair not in descriptions or (source, target) == ("5060", "5060"):
            continue
        negotiated = descriptions[pair]["porta"], descriptions[pair[::-1]]["porta"]
        ports = int(source), int(target)
        udp = bytes.fromhex(raw.replace(":", ""))
        if ports == tuple(port + 1 for port in negotiated) and len(udp) >= 8 and udp[0] >> 6 == 2 and 192 <= udp[1] <= 223:
            continue
        codec = descriptions[pair]["codec"]
        pt, size, _ = PROTOCOLS[codec]
        if ports != negotiated or len(udp) <= 12 or udp[0] != 0x80 or udp[1] & 127 != pt:
            raise ValueError(f"Portas ou cabeçalho RTP diferentes do SDP em {pair}")
        payload = udp[12:]
        if (codec == "OPUS" and len(payload) > 1275) or (codec != "OPUS" and len(payload) != size):
            raise ValueError(f"Tamanho de payload inválido para {codec}")
        yield int(Decimal(arrival) * 1_000_000_000), pair, *struct.unpack_from("!HII", udp, 2), payload


def verify_opus(payloads, tone):
    opus = library()
    error = c_int()
    decoder = opus.opus_decoder_create(8000, 1, byref(error))
    if not decoder or error.value:
        raise ValueError(f"Falha ao iniciar decoder Opus: {error.value}")
    try:
        samples = (c_int16 * 160)()
        pcm = bytearray()
        for payload in payloads:
            block = (c_ubyte * len(payload)).from_buffer_copy(payload)
            if opus.opus_decode(decoder, block, len(payload), samples, len(samples), 0) != len(samples):
                raise ValueError("Quadro Opus de saída diverge de 20 ms")
            pcm.extend(struct.pack("<160h", *samples))
        width = 2 * TONE_WINDOW
        total = SECONDS * 5
        if len(pcm) != total * width:
            raise ValueError("Duração do áudio Opus diverge")
        good = sum(tone_is_present(pcm[i:i + width], tone) for i in range(0, len(pcm), width))
        if good < ceil(total * MIN_TONE_FRACTION):
            raise ValueError(f"Tom de {tone} Hz insuficiente: {good}/{total} janelas")
        return good, total
    finally:
        opus.opus_decoder_destroy(decoder)


def verify_chains(stats, callee_codec, media, calls=1):
    expected = {("PCMA", callee_codec): media[(UAC, SBC)]["bytes"],
                (callee_codec, "PCMA"): media[(UAS, SBC)]["bytes"]}
    for row in stats:
        chain = re.fullmatch(r"(\w+)/(\d+)(?:/\d+)? -> (\w+)/(\d+)(?:/\d+)?", row["chain"])
        if not chain:
            raise ValueError(f"Formato de cadeia NG inesperado: {row['chain']}")
        source, rate, target, target_rate = chain.groups()
        source, target = source.upper(), target.upper()
        size = expected.pop((source, target), None)
        sample_rates = {codec_clock(source), codec_clock(target)} if size is not None else set()
        if "G722" in (source, target):
            sample_rates.add(16_000)
        if (size is None or int(rate) != codec_clock(source) or int(target_rate) != codec_clock(target)
                or (row["num"], row["packets"], row["bytes"]) != (0, calls * FRAMES, size)
                or row["samples"] not in {calls * FRAMES * rate // 50 for rate in sample_rates}):
            raise ValueError(f"Contadores NG divergem dos pacotes capturados: {row}")
    if expected:
        raise ValueError(f"Cadeias NG ausentes: {sorted(expected)}")


def verify_flow(capture, pair, codec, captured, hashes, window, suffix=""):
    if len(captured) != FRAMES:
        raise ValueError(f"Contagem RTP divergente em {pair}: {len(captured)}")
    src, dst = pair
    pt, _, kind = PROTOCOLS[codec]
    _, seq, stamp, ssrc, _ = captured[0]
    stream = Stream(seq, stamp, ssrc, FRAMES, clock_rate=codec_clock(codec))
    for index, (arrival, seq, stamp, ssrc, payload) in enumerate(captured):
        if seq != (stream.seq + index) % 65536:
            raise ValueError(f"RTP reordenado ou com lacuna em {pair}")
        stream.add(seq, stamp, ssrc, payload, arrival, window[0] <= arrival < window[1])
    result = stream.finish(window)
    payloads = [f[-1] for f in captured]
    result.update(pt=pt, codec=codec, bytes=sum(map(len, payloads)))
    if src != SBC:
        if result["payload_sha256"] != hashes[src]:
            raise ValueError(f"A entrada RTP diverge da fonte em {pair}")
    else:
        tone = TONE[UAC if dst == UAS else UAS]
        spec = Leg(f"saida_{dst}", pt, PROTOCOLS[codec][1], kind, tone, True)
        if codec == "OPUS":
            good, total = verify_opus(payloads, tone)
        else:
            audio = capture.with_name(f"saida-{dst}{suffix}.{kind}")
            audio.write_bytes(b"".join(payloads))
            good, total = (verify_g722_audio(audio, spec) if codec == "G722"
                           else verify_audio(audio, spec, SECONDS))
        result.update(tom_hz=tone, janelas_tom=good, janelas_total=total)
    return result


class StandardProbe:
    def __init__(self, callee_codec):
        self.callee_codec = callee_codec
        self.ng_call = None
        self.ng_query = {}

    def sample_call(self, ng):
        deadline = time.monotonic() + SECONDS
        while time.monotonic() < deadline:
            reply = exchange({"command": "list", "limit": 2}, port=ng)
            calls = reply.get("calls", [])
            if reply.get("result") != "ok" or len(calls) > 1:
                raise ValueError("Instância NG não está isolada para uma chamada")
            if calls:
                self.ng_call, = calls
                self.ng_query = exchange({"command": "query", "call-id": self.ng_call}, port=ng)
                streams = query_streams(self.ng_query)
                if len(streams) == 2 and min(streams.values()) > 0:
                    break
            time.sleep(.08)
        save(Path("ng-active.json"), {"call_id": self.ng_call, "query": self.ng_query})

    def validate(self, capture, _codec, stats, uac_source, uas_source):
        uac = verify(capture, 1, WINDOW_SECONDS, include_extents=True)
        uas = verify(capture, 1, WINDOW_SECONDS, "uas", include_extents=True)
        sip = joint_window(uac, uas, WINDOW_SECONDS)
        descriptions = negotiation(capture, self.callee_codec, uac, uas)
        ports = {descriptions[SBC, host]["porta"] for host in (UAC, UAS)}
        streams = query_streams(self.ng_query)
        if (not self.ng_call or self.ng_query.get("result") != "ok"
                or len(ports) != 2 or ports != set(streams) or min(streams.values()) <= 0):
            raise ValueError("Amostra NG diverge das duas portas RTP negociadas")
        frames = {pair: [] for pair in descriptions}
        for arrival, pair, seq, stamp, ssrc, payload in read_frames(capture, descriptions):
            frames[pair].append((arrival, seq, stamp, ssrc, payload))
        hashes = {UAC: digest(uac_source), UAS: digest(uas_source)}
        window = sip["window_start_ns"], sip["window_end_ns"]
        media = {}
        for pair, captured in frames.items():
            media[pair] = verify_flow(capture, pair, descriptions[pair]["codec"], captured, hashes, window)
        verify_chains(stats, self.callee_codec, media)
        return {"sip": sip, "sdp": {f"{a}>{b}": v for (a, b), v in descriptions.items()},
                "rtp": {f"{a}>{b}": v for (a, b), v in media.items()},
                "fontes_sha256": hashes, "pcap_sha256": digest(capture)}


def run(out, runtime, inputs, codec, cpus, calls=1, probe=None):
    config = configure_pair(out, runtime, codec)
    sources = prepare_sources(out, codec)
    if codec == "OPUS" and calls > 1:
        scenario = out / "uas.xml"
        template = scenario.read_text(encoding="utf8")
        if template.count("[media_port]") != 1:
            raise ValueError("Fixture Opus sem uma porta de mídia única no SDP")
        scenario.write_text(template.replace("[media_port]", "[auto_media_port]"), encoding="utf8")
    env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
    env["LD_LIBRARY_PATH"] = f"{runtime}/lib:{runtime}/modules"
    engine = runtime / "bin/rtpengine"
    sip = runtime / "bin/opensips"
    with (out / "parser.log").open("xb") as log:
        subprocess.run([str(sip), "-C", "-f", str(config)], env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
    uas_options = ("-mp", "22000") if codec == "OPUS" else ()
    old = Path.cwd()
    os.chdir(out)
    try:
        return run_processes(engine, sip, inputs / VARIANT / "lib/libbcg729.so.0", config, env,
                             "PCMA", VARIANT, sources[UAC], sources[UAS], calls, calls, cpus,
                             direction_probe=probe if probe is not None else StandardProbe(codec), uas_sipp_options=uas_options)
    finally:
        os.chdir(old)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--evidencias", type=Path, required=True)
    parser.add_argument("--codec-destino", choices=CALLEE_CODECS, required=True)
    parser.add_argument("--lightsail-local", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    profile = lightsail_profile() if args.lightsail_local else {}
    cpus = ((0,), (1,)) if args.lightsail_local else NATIVE_CPUS
    inputs = args.inputs.resolve(strict=True)
    runtime, hashes = setup(args.runtime, inputs)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    result = {**profile, "codec_uac": "PCMA", "codec_uas": args.codec_destino,
              "engine": VARIANT, "core": "9ce3c1744d85bc00feae68e2681fae94373be468",
              "runtime_sha256": hashes, "elf_esperado_sha256": LIBRARY[VARIANT],
              "chamadas": 1, "midia_s": SECONDS, "status": "EM_ANDAMENTO",
              "inicio_utc": datetime.now(timezone.utc).isoformat(), "cpus_sbc": cpus[0], "cpus_gerador": cpus[1]}
    target = out / "piloto.json"
    save(target, result)
    try:
        result.update(run(out, runtime, inputs, args.codec_destino, cpus), status="PASS_FUNCIONAL")
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        result.update(status="INVALIDO", motivo=str(error))
        save(target, result)
        raise
    save(target, result)


if __name__ == "__main__":
    main()
