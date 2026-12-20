"""Valide PCMA contínuo em PCAP local Linux RAW de uma topologia fixa da bancada."""
import argparse
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import file_digest, sha256
import gzip
import ipaddress
import json
import math
from pathlib import Path
import struct

from hold_plan import MAX_MEDIA_SECONDS, media_ports


ENDPOINTS = {last: ipaddress.IPv4Address(f"192.168.56.{last}").packed for last in (10, 20, 30)}
LEGS = {
    (ENDPOINTS[10], ENDPOINTS[20]): ("uac_sbc", (21000, 21199), (20000, 20399), 440),
    (ENDPOINTS[30], ENDPOINTS[20]): ("uas_sbc", (22000, 22199), (20000, 20399), 880),
    (ENDPOINTS[20], ENDPOINTS[10]): ("sbc_uac", (20000, 20399), (21000, 21199), 880),
    (ENDPOINTS[20], ENDPOINTS[30]): ("sbc_uas", (20000, 20399), (22000, 22199), 440),
}
def configured_legs(calls, direct=False):
    sbc, uac, uas = media_ports(calls)
    if direct:
        return {
            (ENDPOINTS[10], ENDPOINTS[30]): ("uac_uas", uac, uas, 440),
            (ENDPOINTS[30], ENDPOINTS[10]): ("uas_uac", uas, uac, 880),
        }
    return {
        (ENDPOINTS[10], ENDPOINTS[20]): ("uac_sbc", uac, sbc, 440),
        (ENDPOINTS[30], ENDPOINTS[20]): ("uas_sbc", uas, sbc, 880),
        (ENDPOINTS[20], ENDPOINTS[10]): ("sbc_uac", sbc, uac, 880),
        (ENDPOINTS[20], ENDPOINTS[30]): ("sbc_uas", sbc, uas, 440),
    }


PCAP_FORMATS = {
    b"\xd4\xc3\xb2\xa1": ("<", 1000), b"\xa1\xb2\xc3\xd4": (">", 1000),
    b"\x4d\x3c\xb2\xa1": ("<", 1), b"\xa1\xb2\x3c\x4d": (">", 1),
}


def decode_alaw(encoded):
    value = encoded ^ 0x55
    nibble = (value & 15) << 4
    segment = (value >> 4) & 7
    magnitude = nibble + 8 if not segment else (nibble + 264) << (segment - 1)
    return magnitude if value & 128 else -magnitude


@lru_cache(maxsize=2)
def tone_frames(frequency):
    levels = [decode_alaw(code) for code in range(256)]
    samples = bytes(min(range(256), key=lambda code: abs(levels[code] - sample))
                    for sample in (4096 * math.sin(2 * math.pi * frequency * pos / 8000) for pos in range(800)))
    return tuple(samples[start:start + 160] for start in range(0, 800, 160))


def generate(seconds):
    for endpoint, frequency in (("uac", 440), ("uas", 880)):
        with Path(f"{endpoint}.alaw").open("xb") as out:
            out.write(b"".join(tone_frames(frequency)) * (seconds * 10))


def packets(stream, ethernet=False):
    header = stream.read(24)
    if len(header) != 24 or header[:4] not in PCAP_FORMATS:
        raise ValueError("captura não é PCAP clássico")
    endian, multiplier = PCAP_FORMATS[header[:4]]
    if struct.unpack_from(endian + "I", header, 20)[0] != (1 if ethernet else 101):
        raise ValueError("Linktype PCAP divergente da interface de ensaio")
    record = struct.Struct(endian + "IIII")
    while fields := stream.read(record.size):
        if len(fields) != record.size:
            raise ValueError("cabeçalho de pacote truncado")
        sec, fraction, saved, original = record.unpack(fields)
        if saved != original or saved > 65535:
            raise ValueError("pacote truncado na captura")
        data = stream.read(saved)
        if len(data) != saved:
            raise ValueError("dados de pacote truncados")
        if ethernet:
            if len(data) < 14 or data[12:14] != b"\x08\x00":
                continue
            data = data[14:]
        yield sec * 1_000_000_000 + fraction * multiplier, data


def routed_pcma(data, leg_config=LEGS):
    if len(data) < 28 or data[0] >> 4 != 4 or data[9] != 17:
        return
    ip_len = (data[0] & 15) * 4
    pair = (data[12:16], data[16:20])
    if pair not in leg_config or len(data) != ip_len + 8 + 172:
        return
    sport, dport = struct.unpack_from("!HH", data, ip_len)
    name, src, dst, hz = leg_config[pair]
    if not src[0] <= sport <= src[1] or not dst[0] <= dport <= dst[1]:
        return
    rtp = ip_len + 8
    if data[rtp] != 0x80 or data[rtp + 1] & 127 != 8:
        return
    seq, ts, ssrc = struct.unpack_from("!HII", data, rtp + 2)
    return name, (sport, dport, ssrc), seq, ts, data[rtp + 12:], hz


@dataclass
class Stream:
    seq: int
    ts: int
    phase: int
    expected: int
    bits: bytearray = field(init=False, repr=False)
    unique: int = 0
    low: int = 0
    high: int = 0
    reordered: int = 0
    duplicate: int = 0
    wrong_payload: int = 0
    wrong_timestamp: int = 0
    invalid_offset: int = 0
    in_window: int = 0
    first_arrival_ns: int | None = None
    last_arrival_ns: int | None = None
    last_rtp_timestamp: int | None = None
    max_arrival_gap_ns: int = 0
    jitter_ns: float = 0.0
    max_jitter_ns: float = 0.0

    def __post_init__(self):
        self.bits = bytearray((self.expected + 32 + 7) // 8)

    def add(self, seq, ts, payload, tones, arrival_ns, in_window):
        # O timestamp distingue as voltas da sequência de 16 bits.
        ticks = ((ts - self.ts + 2**31) % 2**32) - 2**31
        offset, remainder = divmod(ticks, 160)
        if remainder or (self.seq + offset) % 65536 != seq:
            self.wrong_timestamp += 1
            return
        if not -16 <= offset < self.expected + 16:
            self.invalid_offset += 1
            return
        index, bit = divmod(offset + 16, 8)
        mask = 1 << bit
        if self.bits[index] & mask:
            self.duplicate += 1
            return
        self.bits[index] |= mask
        self.unique += 1
        self.reordered += offset < self.high
        self.low = min(self.low, offset)
        self.high = max(self.high, offset)
        self.wrong_payload += payload != tones[(self.phase + offset) % 5]
        if in_window:
            self.in_window += 1
            if self.last_arrival_ns is None:
                self.first_arrival_ns = arrival_ns
            else:
                gap = arrival_ns - self.last_arrival_ns
                step = ((ts - self.last_rtp_timestamp + (1 << 31)) % (1 << 32)) - (1 << 31)
                difference = abs(gap - step * 125_000)
                self.jitter_ns += (difference - self.jitter_ns) / 16
                self.max_jitter_ns = max(self.max_jitter_ns, self.jitter_ns)
                self.max_arrival_gap_ns = max(self.max_arrival_gap_ns, gap)
            self.last_arrival_ns = arrival_ns
            self.last_rtp_timestamp = ts

    def fingerprint(self, flow):
        return (flow, ((self.seq + self.low) % 65536), ((self.ts + 160 * self.low) % (1 << 32)),
                hex(int.from_bytes(self.bits, "little") >> (self.low + 16)))


class CaptureDigest:
    def __init__(self, stream, limit):
        self.stream = stream
        self.limit = limit
        self.digest = sha256()
        self.count = 0

    def read(self, size):
        block = self.stream.read(size)
        self.count += len(block)
        if self.limit is not None and self.count > self.limit:
            raise ValueError("PCAP descompactado excedeu o limite de bytes")
        self.digest.update(block)
        return block


def inspect(path, calls, seconds, window=None, direct=False, ethernet=False, *, allowed_ports=None,
            max_pcap_bytes=None):
    groups = defaultdict(dict)
    leg_config = configured_legs(calls, direct)
    if allowed_ports is not None and set(allowed_ports) != {value[0] for value in leg_config.values()}:
        raise ValueError("prova de portas SDP precisa cobrir todas as pernas RTP")
    tones = {hz: tone_frames(hz) for hz in (440, 880)}
    expected = seconds * 50
    compressed = path.suffix == ".gz"
    stream = gzip.open(path, "rb") if compressed else path.open("rb", buffering=1024 * 1024)
    with stream as capture:
        source = CaptureDigest(capture, max_pcap_bytes) if compressed else capture
        for clock, raw in packets(source, ethernet=direct or ethernet):
            media = routed_pcma(raw, leg_config)
            if media is None:
                continue
            name, flow, seq, ts, payload, hz = media
            streams = groups[name]
            if flow not in streams:
                if len(streams) >= calls * 2:
                    raise ValueError(f"quantidade inesperada de fluxos {name}")
                streams[flow] = Stream(seq, ts, tones[hz].index(payload) if payload in tones[hz] else 0, expected)
            streams[flow].add(seq, ts, payload, tones[hz], clock, window is None or window[0] <= clock < window[1])
        if compressed:
            digest = source.digest.hexdigest()
        else:
            capture.seek(0)
            digest = file_digest(capture, "sha256").hexdigest()
    result = {"pcap_sha256": digest, "expected_frames_per_flow": expected, "legs": {}}
    if compressed:
        result["pcap_bytes"] = source.count
    valid = True
    for name, *_ in leg_config.values():
        streams = groups[name]
        values = list(streams.values())
        sizes = [s.unique for s in values]
        params = {
            "flows": len(values), "frames": sum(sizes),
            "destination_ports": sorted({key[1] for key in streams}),
            "min_frames_per_flow": min(sizes, default=0),
            "max_frames_per_flow": max(sizes, default=0),
            "reordered": sum(s.reordered for s in values),
            "duplicates": sum(s.duplicate for s in values),
            "payload_errors": sum(s.wrong_payload for s in values),
            "cadence_errors": sum(s.wrong_timestamp for s in values),
            "offset_errors": sum(s.invalid_offset for s in values),
            "max_arrival_gap_ms": max((s.max_arrival_gap_ns for s in values), default=0) / 1_000_000,
            "max_jitter_ms": max((s.max_jitter_ns for s in values), default=0) / 1_000_000,
            "sequence_gaps": sum(s.high - s.low + 1 - s.unique for s in values),
            "sequence_sha256": sha256(json.dumps(sorted(s.fingerprint(key) for key, s in streams.items()))
                                     .encode("ascii")).hexdigest(),
        }
        if window is not None:
            params["window_frames"] = sum(s.in_window for s in values)
            params["window_min_frames_per_flow"] = min((s.in_window for s in values), default=0)
            window_frames = (window[1] - window[0]) // 20_000_000
            # O relógio de chegada pode deslocar uma borda em até duas amostras.
            arrival_limits_ns = 250_000_000
            params["window_boundary_gap_ms"] = max(
                (max((s.first_arrival_ns or window[1]) - window[0], window[1] - (s.last_arrival_ns or window[0]))
                 for s in values), default=window[1] - window[0]) / 1_000_000
            params["window_continuous"] = (
                params["window_min_frames_per_flow"] >= window_frames - 2
                and params["window_boundary_gap_ms"] <= arrival_limits_ns / 1_000_000
                and params["max_arrival_gap_ms"] <= arrival_limits_ns / 1_000_000
            )
            valid &= params["window_continuous"]
        valid &= len(values) == calls and all(count == expected for count in sizes) and not any(
            params[key] for key in ("duplicates", "payload_errors", "cadence_errors", "offset_errors", "sequence_gaps"))
        if allowed_ports is not None:
            observed = {flow[:2] for flow in streams}
            params["sdp_ports_match"] = observed == allowed_ports[name]
            valid &= params["sdp_ports_match"]
        result["legs"][name] = params
    result["valid"] = bool(valid)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    gen = actions.add_parser("generate")
    gen.add_argument("seconds", type=int)
    check = actions.add_parser("inspect")
    check.add_argument("capture", type=Path)
    check.add_argument("--calls", type=int, required=True)
    check.add_argument("--seconds", type=int, required=True)
    check.add_argument("--sip", type=Path)
    check.add_argument("--sdp-ports", type=Path)
    check.add_argument("--max-pcap-bytes", type=int, help="Teto descompactado para a evidência gzip")
    check.add_argument("--direct", action="store_true")
    check.add_argument("--ethernet", action="store_true")
    args = parser.parse_args()
    if not 2 <= args.seconds <= MAX_MEDIA_SECONDS:
        parser.error(f"duração fora da faixa de 2 a {MAX_MEDIA_SECONDS} s")
    if args.action == "generate":
        generate(args.seconds)
        return 0
    try:
        media_ports(args.calls)
    except ValueError as error:
        parser.error(str(error))
    window = None
    if args.sip:
        info = json.loads(args.sip.read_text(encoding="utf-8"))
        window = info["window_start_ns"], info["window_end_ns"]
    allowed = None
    if args.sdp_ports:
        allowed = {name: {tuple(ports) for ports in pairs}
                   for name, pairs in json.loads(args.sdp_ports.read_bytes()).items()}
    if args.max_pcap_bytes is not None and (args.capture.suffix != ".gz" or args.max_pcap_bytes < 24):
        parser.error("O teto descompactado exige evidência gzip e ao menos 24 bytes")
    result = inspect(args.capture, args.calls, args.seconds, window, direct=args.direct, ethernet=args.ethernet,
                     allowed_ports=allowed, max_pcap_bytes=args.max_pcap_bytes)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
