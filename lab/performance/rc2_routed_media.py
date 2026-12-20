"""Valide RTP G.711/G.729 de uma captura da bancada sem reter o PCAP em memória."""
import argparse
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import file_digest, sha256
import ipaddress
import json
import math
from pathlib import Path
from typing import Any
import struct
import subprocess
import tempfile
from typing import BinaryIO

from hold_plan import MAX_MEDIA_SECONDS, media_ports
from hold_rtp import packets
from hold_sip import SBC, UAC, UAS, joint_window, verify
from rc2_report import CODECS, OUTPUT, sdp_ports


REORDER_PACKETS = 32
PTIME_NS = 20_000_000
TONE_WINDOW = 1600
MIN_TONE_FRACTION = .9
PERIOD = 200


@dataclass(frozen=True)
class Leg:
    name: str
    pt: int
    payload_bytes: int
    ffmpeg_format: str
    tone: int
    output: bool


def legs(codec):
    pt = CODECS[codec]
    g711 = {"PCMA": "alaw", "PCMU": "mulaw"}[codec]
    return {
        (UAC, SBC): Leg("g711_entrada", pt, 160, g711, 440, False),
        (UAS, SBC): Leg("g729_entrada", 18, 20, "g729", 880, False),
        (SBC, UAC): Leg("g711_saida", pt, 160, g711, 880, True),
        (SBC, UAS): Leg("g729_saida", 18, 20, "g729", 440, True),
    }


@dataclass
class Stream:
    seq: int
    timestamp: int
    ssrc: int
    expected: int
    sink: BinaryIO | None = None
    clock_rate: int = 8000
    pending: dict[int, bytes] = field(default_factory=dict, init=False)
    origin: int | None = None
    next_offset: int | None = None
    highest: int = 0
    in_window: int = 0
    first: int | None = None
    last: int | None = None
    max_gap: int = 0
    last_timestamp: int | None = None
    jitter: float = 0
    max_jitter: float = 0
    prefix: Any = field(default_factory=sha256, init=False, repr=False)
    payload: Any = field(default_factory=sha256, init=False, repr=False)

    def add(self, sequence, timestamp, ssrc, media, arrival, in_window):
        ticks = ((timestamp - self.timestamp + 2**31) % 2**32) - 2**31
        index, fraction = divmod(ticks, self.clock_rate // 50)
        if ssrc != self.ssrc or fraction or sequence != (self.seq + index) % 65536:
            raise ValueError("SSRC, sequência ou cadência RTP divergente")
        if not -REORDER_PACKETS <= index < self.expected + REORDER_PACKETS:
            raise ValueError("RTP fora da duração reservada")
        if index in self.pending or (self.next_offset is not None and index < self.next_offset):
            raise ValueError("Pacote RTP duplicado ou reordenado além da margem")
        self.highest = max(self.highest, index)
        self.pending[index] = media
        if self.next_offset is None and self.highest - min(self.pending) >= REORDER_PACKETS:
            self.start()
        self.drain()
        if self.next_offset is not None and self.highest - self.next_offset >= REORDER_PACKETS:
            raise ValueError("Lacuna RTP ultrapassou a margem de reordenação")
        if in_window:
            self.in_window += 1
            if self.last is None:
                self.first = arrival
            else:
                gap = arrival - self.last
                step = ((timestamp - self.last_timestamp + 2**31) % 2**32) - 2**31
                difference = abs(gap - step * (1_000_000_000 / self.clock_rate))
                self.jitter += (difference - self.jitter) / 16
                self.max_gap = max(self.max_gap, gap)
                self.max_jitter = max(self.max_jitter, self.jitter)
            self.last = arrival
            self.last_timestamp = timestamp

    def start(self):
        self.origin = self.next_offset = min(self.pending)

    def drain(self):
        while self.next_offset in self.pending:
            media = self.pending.pop(self.next_offset)
            self.payload.update(media)
            if self.next_offset - self.origin < 200:
                self.prefix.update(media)
            if self.sink is not None:
                self.sink.write(media)
            self.next_offset += 1

    def finish(self, window):
        if self.origin is None:
            self.start()
        self.drain()
        if self.pending or self.next_offset - self.origin != self.expected:
            raise ValueError("Sequência RTP incompleta ao fim da captura")
        start, end = window
        if (self.first is None or self.in_window < (end-start)//PTIME_NS - 2
                or max(self.first-start, end-self.last, self.max_gap) > 250_000_000):
            raise ValueError("Áudio RTP insuficiente na janela SIP")
        if self.sink is not None:
            self.sink.close()
        return {"ssrc": self.ssrc, "seq": (self.seq + self.origin) % 65536,
                "timestamp": (self.timestamp + (self.clock_rate // 50)*self.origin) % 2**32,
                "payload_sha256": self.payload.hexdigest(), "frames": self.expected,
                "prefix_sha256": self.prefix.hexdigest(), "window_frames": self.in_window,
                "max_arrival_gap_ms": self.max_gap / 1_000_000, "max_jitter_ms": self.max_jitter / 1_000_000}


def media_packets(stream, specifications, ports, *, ethernet=False):
    addresses = {ipaddress.IPv4Address(host).packed: host for host in (UAC, SBC, UAS)}
    for arrival, data in packets(stream, ethernet=ethernet):
        if len(data) < 28 or data[0] >> 4 != 4 or data[9] != 17:
            continue
        header = (data[0] & 15) * 4
        if header < 20 or len(data) < header + 8:
            raise ValueError("Cabeçalho IPv4/UDP inválido")
        pair = addresses.get(data[12:16]), addresses.get(data[16:20])
        if pair not in specifications:
            continue
        sport, dport, udp_length = struct.unpack_from("!HHH", data, header)
        udp = data[header+8:]
        if sport == 5060 and dport == 5060:
            continue
        key = sport, dport
        if key not in ports[pair]:
            if ((sport-1, dport-1) in ports[pair] and len(udp) >= 8
                    and udp[0] >> 6 == 2 and 192 <= udp[1] <= 223):
                continue
            raise ValueError(f"UDP com portas não anunciadas no SDP da perna {specifications[pair].name}")
        spec = specifications[pair]
        if (len(udp) != 12 + spec.payload_bytes or udp_length != 8 + len(udp)
                or udp[0] != 0x80 or udp[1] & 127 != spec.pt):
            raise ValueError(f"Formato RTP diferente do perfil em {spec.name}")
        yield arrival, pair, key, *struct.unpack_from("!HII", udp, 2), udp[12:]


@lru_cache(maxsize=2)
def harmonics(hz):
    angle = 2*math.pi*hz/8000
    return ([math.cos(angle*i) for i in range(PERIOD)], [math.sin(angle*i) for i in range(PERIOD)])


def tone_is_present(raw, hz):
    samples = struct.unpack("<1600h", raw)
    energy = sum(value*value for value in samples) - sum(samples)**2 / TONE_WINDOW
    if energy < TONE_WINDOW * 100**2:
        return False
    phases = [sum(samples[index::PERIOD]) for index in range(PERIOD)]
    cosine, sine = harmonics(hz)
    real = sum(value*weight for value, weight in zip(phases, cosine))
    imag = sum(value*weight for value, weight in zip(phases, sine))
    return 2*(real**2 + imag**2) >= .8*TONE_WINDOW*energy


def verify_audio(path, leg, seconds):
    command = ["ffmpeg", "-nostdin", "-v", "error", "-f", leg.ffmpeg_format]
    if leg.ffmpeg_format != "g729":
        command.extend(("-ar", "8000", "-ac", "1"))
    command.extend(("-i", str(path), "-f", "s16le", "-ac", "1", "-ar", "8000", "pipe:1"))
    good = total = 0
    with subprocess.Popen(command, stdout=subprocess.PIPE) as decoder:
        try:
            while block := decoder.stdout.read(2*TONE_WINDOW):
                if len(block) != 2*TONE_WINDOW:
                    raise ValueError("Decodificação deixou uma janela PCM truncada")
                total += 1
                good += tone_is_present(block, leg.tone)
            if decoder.wait(timeout=5) or total != seconds*5 or good < math.ceil(total * MIN_TONE_FRACTION):
                raise ValueError(f"Tom de {leg.tone} Hz insuficiente em {leg.name}: {good}/{total} janelas")
        finally:
            if decoder.poll() is None:
                decoder.kill()
    return good, total


def fixture_digest(source, size):
    payload = source.read_bytes()
    if not payload or size <= 0:
        raise ValueError("Fonte de áudio vazia")
    loops, tail = divmod(size, len(payload))
    digest = sha256()
    for _ in range(loops):
        digest.update(payload)
    digest.update(payload[:tail])
    return digest.hexdigest()


def count_legs(capture, sip_capture, codec, calls, *, ethernet=False):
    """Conte pacotes no endpoint anunciado, inclusive em fluxos com lacunas."""
    specs = legs(codec)
    ports = sdp_ports(sip_capture, CODECS[codec], calls)
    counts = {leg.name: 0 for leg in specs.values()}
    with capture.open("rb") as pcap:
        for _, pair, *_ in media_packets(pcap, specs, ports, ethernet=ethernet):
            counts[specs[pair].name] += 1
    return counts


def inspect(capture, sip_capture, codec, calls, seconds, window_seconds, inputs, audio=False, *, ethernet=False):
    media_ports(calls)
    if not 1 <= window_seconds <= seconds <= MAX_MEDIA_SECONDS:
        raise ValueError("Patamar de mídia fora do orçamento")
    specs = legs(codec)
    sip = joint_window(verify(sip_capture, calls, window_seconds),
                       verify(sip_capture, calls, window_seconds, "uas"), window_seconds)
    window = sip["window_start_ns"], sip["window_end_ns"]
    ports = sdp_ports(sip_capture, CODECS[codec], calls)
    expected = seconds*50
    sources = {"g711_entrada": fixture_digest(inputs/codec/"source.g711", expected*160),
               "g729_entrada": fixture_digest(inputs/"source.g729", expected*20)}
    references = dict(zip(("g711_saida", "g729_saida"), OUTPUT[codec]))
    streams, results = {pair: {} for pair in specs}, {}
    with tempfile.TemporaryDirectory(dir=capture.parent, prefix="audio-rc2-") as area:
        try:
            with capture.open("rb") as pcap:
                for arrival, pair, key, seq, ts, ssrc, media in media_packets(pcap, specs, ports, ethernet=ethernet):
                    spec = specs[pair]
                    current = streams[pair]
                    if key not in current:
                        path = Path(area)/f"{spec.name}-{key[1]}.raw" if audio and spec.output else None
                        current[key] = (Stream(seq, ts, ssrc, expected, path.open("xb") if path else None), path)
                    current[key][0].add(seq, ts, ssrc, media, arrival, window[0] <= arrival < window[1])
                pcap.seek(0)
                capture_digest = file_digest(pcap, "sha256").hexdigest()
            for pair, spec in specs.items():
                if set(streams[pair]) != ports[pair]:
                    raise ValueError(f"Fluxos RTP ausentes em {spec.name}")
                flow_report = []
                decoded = []
                decoded_by_digest = {}
                for key, (stream, path) in sorted(streams[pair].items()):
                    evidence = stream.finish(window)
                    if spec.name in sources and evidence["payload_sha256"] != sources[spec.name]:
                        raise ValueError(f"Áudio divergente da fonte em {spec.name}")
                    if spec.name in references and evidence["prefix_sha256"] != references[spec.name]:
                        raise ValueError(f"Primeiros 200 quadros divergiram da referência em {spec.name}")
                    flow_report.append((key, evidence))
                    if path:
                        digest = evidence["payload_sha256"]
                        if digest not in decoded_by_digest:
                            decoded_by_digest[digest] = verify_audio(path, spec, seconds)
                        decoded.append(decoded_by_digest[digest])
                payloads = sorted(e["payload_sha256"] for _, e in flow_report)
                # Compare cabeçalhos normalizados e payload entre pontos da mesma perna.
                packet_fields = ("ssrc", "seq", "timestamp", "payload_sha256", "frames")
                comparable = [{key: evidence[key] for key in packet_fields} for _, evidence in flow_report]
                stream_signature = sha256(json.dumps(
                    list(zip(sorted(streams[pair]), comparable)), sort_keys=True).encode("ascii")).hexdigest()
                results[spec.name] = {
                    "pt": spec.pt, "fluxos": calls, "pacotes": expected*calls,
                    "sequence_sha256": stream_signature,
                    "audio_sha256": sha256(json.dumps(payloads).encode("ascii")).hexdigest(),
                    "janela_min_pacotes_por_fluxo": min(e["window_frames"] for _, e in flow_report),
                    "max_arrival_gap_ms": max(e["max_arrival_gap_ms"] for _, e in flow_report),
                    "max_jitter_ms": max(e["max_jitter_ms"] for _, e in flow_report),
                    "janelas_de_tom_validas": sum(good for good,_ in decoded) if decoded else None,
                    "janelas_de_tom_total": sum(total for _,total in decoded) if decoded else None,
                }
        finally:
            for group in streams.values():
                for stream, _ in group.values():
                    if stream.sink is not None:
                        stream.sink.close()
    return {"valid": True, "sip": sip, "pcap_sha256": capture_digest, "legs": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("sip_capture", type=Path)
    parser.add_argument("--codec", choices=CODECS, required=True)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--window", type=int, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--audio", action="store_true")
    parser.add_argument("--ethernet", action="store_true")
    parser.add_argument("--counts-only", action="store_true")
    a = parser.parse_args()
    try:
        if a.counts_only:
            result = count_legs(a.capture, a.sip_capture, a.codec, a.calls, ethernet=a.ethernet)
        else:
            result = inspect(a.capture, a.sip_capture, a.codec, a.calls, a.seconds, a.window,
                             a.inputs, audio=a.audio, ethernet=a.ethernet)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Falha de validação RC.2: {exc}\n")
