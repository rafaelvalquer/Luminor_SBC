#!/usr/bin/env python3
"""Audita continuidade RTP do P4 sem transcodificação por diálogo e em streaming."""

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
import gzip
from hashlib import file_digest, sha256
import json
import math
from pathlib import Path
import re
import struct
import zlib

from audit_delete_rtp_counters import evidence
from rtp_analysis import _ipv4_udp, _iter_pcap
from scenarios import CODEC_PROFILE, RTP_20MS_BYTES


PORT = 31998
MARKERS = {b"LUMINOR-P4-WIRE-BEGIN", b"LUMINOR-P4-WIRE-END"}
GUARD_S = 1.0
RANGE_TOLERANCE_S = 0.5
MAX_MEDIA_GAP_S = 0.25
MAX_WINDOW_S = 1800
MAX_RECORD_LAG_S = 1.0
SEQUENCE_HALF = 32768
MAX_DIALOGUE_S = SEQUENCE_HALF * 0.02
BITMAP_BYTES = 65536 // 8
MIN_QUIET_S = 0.02


@dataclass(frozen=True)
class GzipCapture:
    path: Path

    def open(self, mode):
        return gzip.open(self.path, mode)


def recorder_evidence(directory):
    entries = {}
    for line in (directory / "manifest.sha256").read_text().splitlines():
        digest, name = line.split("  ", 1)
        name = name.removeprefix("./")
        if name in entries:
            raise ValueError(f"entrada duplicada no manifesto RTP: {name}")
        entries[name] = digest
    hashes = {}

    def verify(name):
        with (directory / name).open("rb") as stream:
            hashes[name] = file_digest(stream, "sha256").hexdigest()
        if hashes[name] != entries.get(name):
            raise ValueError(f"artefato RTP sem SHA-256 confirmado: {name}")

    verify("recorder.json")
    metadata = json.loads((directory / "recorder.json").read_bytes())
    if metadata.get("capture_complete", True) is not True:
        raise ValueError("o gravador reportou captura RTP incompleta")
    capture_format = metadata.get("format", "raw")
    names = {"raw": "rtp-headers.pcap", "gzip": "rtp-headers.pcap.gz"}
    if capture_format not in names or any(
            name in entries for kind, name in names.items() if kind != capture_format):
        raise ValueError("formato de captura RTP não reconhecido ou manifesto ambíguo")
    capture_name = names[capture_format]
    verify("rtp-headers.log")
    log = (directory / "rtp-headers.log").read_text(encoding="utf-8")
    counts = re.findall(r"^(\d+) packets captured$", log, re.M)
    drops = re.findall(r"^(\d+) packets dropped by kernel$", log, re.M)
    if len(counts) != 1 or int(counts[0]) <= 0 or drops != ["0"]:
        raise ValueError("tcpdump RTP sem contagem única e zero descartes comprovados")
    start, end = metadata["started_epoch"], metadata["ended_epoch"]
    if (metadata["schema"] != 1 or metadata["snaplen"] != 96
            or type(metadata["cpu"]) is not int or metadata["cpu"] < 0
            or not isinstance(metadata["filter"], str) or not metadata["filter"].strip()
            or not isinstance(metadata["argv"], list) or not metadata["argv"]
            or not all(isinstance(item, str) and item for item in metadata["argv"])
            or not all(map(math.isfinite, (start, end))) or not start < end):
        raise ValueError("metadados do recorder RTP inválidos")
    verify(capture_name)
    capture = directory / capture_name
    return int(counts[0]), hashes, (start, end), GzipCapture(capture) if capture_format == "gzip" else capture


@dataclass
class Stream:
    seen: bytearray | None = None
    in_window: bytearray | None = None
    first: float | None = None
    last: float | None = None
    highest_index: int | None = None
    window_low: int | None = None
    window_high: int | None = None
    window_packets: int = 0
    max_gap_s: float = 0.0
    duplicates: int = 0
    reordered: int = 0

    def observe(self, at, index, in_window):
        if self.seen is None:
            self.seen = bytearray(BITMAP_BYTES)
        encoded = index + 32768
        byte, bit = encoded >> 3, 1 << (encoded & 7)
        duplicate = bool(self.seen[byte] & bit)
        if in_window:
            if self.in_window is None:
                self.in_window = bytearray(BITMAP_BYTES)
            self.in_window[byte] |= bit
            self.window_packets += 1
            if self.window_low is None or index < self.window_low:
                self.window_low = index
            if self.window_high is None or index > self.window_high:
                self.window_high = index
            self.duplicates += duplicate
            self.reordered += (not duplicate and self.highest_index is not None and index < self.highest_index)
            if not duplicate and self.last is not None:
                gap = at - self.last
                if gap > self.max_gap_s:
                    self.max_gap_s = gap
        self.seen[byte] |= bit
        if self.highest_index is None or index > self.highest_index:
            self.highest_index = index
        if self.first is None or at < self.first:
            self.first = at
        if self.last is None or at > self.last:
            self.last = at

    def missing_from(self, other):
        observed = int.from_bytes(self.in_window or b"", "little")
        opposite = int.from_bytes(other.seen or b"", "little")
        return (observed & ~opposite).bit_count()

    def sequence_gaps(self):
        if self.window_low is None:
            return 0
        span = self.window_high - self.window_low + 1
        bits = int.from_bytes(self.seen, "little") >> (self.window_low + 32768)
        return span - (bits & ((1 << span) - 1)).bit_count()

    def covers(self, start, stop):
        return (self.window_packets > 0 and self.first is not None
                and self.first <= start + RANGE_TOLERANCE_S
                and self.last >= stop - RANGE_TOLERANCE_S)


@dataclass
class Direction:
    daemon: int
    call_end: float
    name: str
    active_start: float
    active_end: float
    closed: float
    ingress: Stream = field(default_factory=Stream)
    egress: Stream = field(default_factory=Stream)
    identity: tuple | None = None
    divergences: int = 0
    min_index: int = 0
    max_index: int = 0

    def observe(self, stream, at, seq, timestamp, ssrc, in_window):
        if self.identity is None:
            self.identity = (seq, timestamp, ssrc)
        origin, tick, source = self.identity
        index = ((seq - origin + SEQUENCE_HALF) & 0xffff) - SEQUENCE_HALF
        if (ssrc != source or (timestamp - tick) & 0xffffffff != (160 * index) & 0xffffffff):
            self.divergences += 1
            return
        if index < self.min_index:
            self.min_index = index
        if index > self.max_index:
            self.max_index = index
        if self.max_index - self.min_index >= SEQUENCE_HALF:
            raise ValueError("sequência RTP atingiu meia-volta no mesmo diálogo")
        stream.observe(at, index, in_window)

    def report(self, window_start, window_end):
        left, right = max(window_start, self.active_start), min(window_end, self.active_end)
        stable = right - left > 2 * RANGE_TOLERANCE_S
        return {
            "ng_port": self.daemon, "delete_ack_epoch": self.call_end, "direction": self.name,
            "sustained_overlap_s": max(0, right - left), "stable_overlap": stable,
            "ingress": self.ingress.window_packets, "egress": self.egress.window_packets,
            "ingress_without_egress": self.ingress.missing_from(self.egress),
            "egress_without_ingress": self.egress.missing_from(self.ingress),
            "duplicates": self.ingress.duplicates + self.egress.duplicates,
            "reordered": self.ingress.reordered + self.egress.reordered,
            "ingress_sequence_gaps": self.ingress.sequence_gaps(), "egress_sequence_gaps": self.egress.sequence_gaps(),
            "identity_discrepancies": self.divergences,
            "ingress_max_gap_ms": round(self.ingress.max_gap_s * 1000, 3),
            "egress_max_gap_ms": round(self.egress.max_gap_s * 1000, 3),
            "long_media_gap": stable and max(self.ingress.max_gap_s, self.egress.max_gap_s) > MAX_MEDIA_GAP_S,
            "no_ingress": stable and self.ingress.window_packets == 0,
            "no_egress": stable and self.egress.window_packets == 0,
            "coverage_gaps": stable and not (self.ingress.covers(left, right) and self.egress.covers(left, right)),
        }


def flow_index(sessions, window):
    flows = defaultdict(list)
    directions = []
    for (daemon, end), session in sessions.items():
        if session["offered"] > window[1] + GUARD_S or session["closed"] < window[0] - GUARD_S:
            continue
        if session["closed"] - session["offered"] >= MAX_DIALOGUE_S:
            raise ValueError("intervalo do diálogo RTP excede o limite de meia-volta a 20 ms")
        caller, callee, offer, answer = (session[name] for name in ("caller", "callee", "offer", "answer"))
        for name, sent, received in (
            ("forward", (*caller, *answer), (*offer, *callee)),
            ("reverse", (*callee, *offer), (*answer, *caller)),
        ):
            index = len(directions)
            direction = Direction(daemon, end, name, session["answered"], session["deleted"], session["closed"])
            directions.append(direction)
            flows[sent].append((session["offered"], session["closed"], index, direction.ingress))
            flows[received].append((session["answered"], session["deleted"], index, direction.egress))
    starts = {}
    for key, reservations in flows.items():
        reservations.sort(key=lambda row: row[0])
        if any(left[1] >= right[0] for left, right in zip(reservations, reservations[1:])):
            raise ValueError("duas sessões reclamam a mesma tupla RTP simultaneamente")
        starts[key] = [row[0] for row in reservations]
    return flows, starts, directions


def marker_identity(frame, linktype):
    return {"linktype": linktype, "sha256": sha256(frame).hexdigest()}


def audit(packets, sessions, window, expected_records, recorder_interval, *, codec="PCMA", quiet_frames=None,
          marker_frames=None, record_marker_identity=False):
    start, stop = window
    if not all(map(math.isfinite, window)) or not 0 < stop - start <= MAX_WINDOW_S:
        raise ValueError(f"janela RTP inválida ou acima de {MAX_WINDOW_S} s")
    flows, starts, directions = flow_index(sessions, window)
    payload_type = CODEC_PROFILE[codec]["pt"]
    expected_ip_bytes = 20 + 8 + 12 + RTP_20MS_BYTES[codec]
    pending = deque(sorted((min(direction.closed, stop + GUARD_S), index)
                           for index, direction in enumerate(directions)))
    rows = [None] * len(directions)
    if quiet_frames is not None and (type(quiet_frames) is not int or quiet_frames <= 0):
        raise ValueError("quantidade de quadros de mídia inválida para o perfil pré-BYE")
    qualified_quiet = 0
    quiet_failures = 0
    minimum_bye_s = minimum_delete_s = math.inf
    resident = set()
    peak_resident = retired_before_eof = 0
    latest = -math.inf

    def finalize(index):
        nonlocal qualified_quiet, quiet_failures, minimum_bye_s, minimum_delete_s
        direction = directions[index]
        rows[index] = direction.report(start, stop)
        if quiet_frames is not None:
            session = sessions[direction.daemon, direction.call_end]
            if start <= session["offered"] and session["closed"] <= stop:
                qualified_quiet += 1
                incoming, outgoing = direction.ingress, direction.egress
                bye, delete = session["first_bye"], session["delete_request"]
                if not session["answered"] <= bye <= delete <= direction.call_end:
                    raise ValueError("encerramento SIP/NG fora de ordem no perfil pré-BYE")
                have_both = incoming.last is not None and outgoing.last is not None
                last_media = max(incoming.last, outgoing.last) if have_both else None
                before_bye = bye - last_media if have_both else None
                before_delete = delete - last_media if have_both else None
                enough_quiet = have_both and before_bye >= MIN_QUIET_S and before_delete >= MIN_QUIET_S
                exact_frames = incoming.window_packets == outgoing.window_packets == quiet_frames
                passed = enough_quiet and exact_frames
                quiet_failures += not passed
                if have_both:
                    minimum_bye_s = min(minimum_bye_s, before_bye)
                    minimum_delete_s = min(minimum_delete_s, before_delete)
                rows[index]["pre_bye_quiet"] = {
                    "last_media_to_bye_ms": round(before_bye * 1000, 3) if have_both else None,
                    "last_media_to_delete_request_ms": round(before_delete * 1000, 3) if have_both else None,
                    "exact_frames": exact_frames,
                    "passed": passed,
                }
                if not passed:
                    rows[index]["pre_bye_quiet"]["failure_last_packets"] = {
                        name: {
                            "epoch": stream.last,
                            "to_bye_ms": round((bye - stream.last) * 1000, 3) if stream.last is not None else None,
                            "to_delete_request_ms": round((delete - stream.last) * 1000, 3)
                            if stream.last is not None else None,
                        }
                        for name, stream in (("ingress", incoming), ("egress", outgoing))
                    }
        for stream in (direction.ingress, direction.egress):
            stream.seen = stream.in_window = None
        resident.discard(index)

    markers = {}
    marker_evidence = {}
    records = unowned = 0
    for records, (at, raw, link) in enumerate(packets, 1):
        if not math.isfinite(at):
            raise ValueError(f"timestamp inválido na captura RTP: {records}")
        latest = max(latest, at)
        watermark = latest - MAX_RECORD_LAG_S
        if at < watermark:
            raise ValueError(f"registro RTP atrasado além da tolerância de ordem do PCAP: {records}")
        # Uma reserva pode possuir um pacote exatamente no timestamp de término.
        while pending and pending[0][0] < watermark:
            _, index = pending.popleft()
            retired_before_eof += index in resident
            finalize(index)
        packet = _ipv4_udp(raw, link)
        if packet is None:
            raise ValueError(f"registro inválido na captura RTP: {records}")
        src, dst, sport, dport, data, ip_total = packet
        if src == dst == "127.0.0.1" and dport == PORT and data in MARKERS:
            if data in markers:
                raise ValueError("marcador de cobertura RTP duplicado")
            if marker_frames is not None and (link != 1 or raw != marker_frames.get(data)):
                raise ValueError("bytes do marcador RTP divergentes da captura de controle Ethernet")
            markers[data] = (records, at)
            if record_marker_identity:
                marker_evidence[data.decode("ascii")] = marker_identity(raw, link)
            continue
        if not start - GUARD_S <= at <= stop + GUARD_S:
            continue
        if b"LUMINOR-P4-WIRE-BEGIN" not in markers or b"LUMINOR-P4-WIRE-END" in markers:
            raise ValueError("a ordem do PCAP não comprova cobertura RTP")
        if len(data) >= 2 and data[0] >> 6 == 2 and 192 <= data[1] <= 223:
            continue  # RTCP usa o mesmo filtro UDP do recorder.
        if len(data) < 12 or data[0] != 0x80 or data[1] & 0x7f != payload_type or ip_total != expected_ip_bytes:
            raise ValueError(f"cabeçalho IPv4/RTP {codec} inesperado no registro {records}")
        key = src, sport, dst, dport
        owner = bisect_right(starts.get(key, ()), at) - 1
        if owner < 0 or at > flows[key][owner][1]:
            unowned += start <= at < stop
            continue
        _, _, index, stream = flows[key][owner]
        if rows[index] is not None:
            raise ValueError(f"registro RTP pertence a uma direção já encerrada: {records}")
        direction = directions[index]
        direction.observe(stream, at, *struct.unpack_from("!HII", data, 2), start <= at < stop)
        if stream.seen is not None and index not in resident:
            resident.add(index)
            peak_resident = max(peak_resident, len(resident))
    if records != expected_records:
        raise ValueError("número de registros PCAP diverge do tcpdump RTP")
    begin, end = (markers.get(name) for name in (b"LUMINOR-P4-WIRE-BEGIN", b"LUMINOR-P4-WIRE-END"))
    if not begin or not end or not (begin[0] < end[0] and recorder_interval[0] <= begin[1] <= start - GUARD_S
                                    < stop + GUARD_S <= end[1] <= recorder_interval[1]):
        raise ValueError("marcadores RTP não cobrem a janela e sua folga")
    for _, index in pending:
        finalize(index)
    if not any(row["stable_overlap"] for row in rows):
        raise ValueError("nenhum diálogo confirmado com sobreposição sustentada")
    gates = ("ingress_without_egress", "egress_without_ingress", "duplicates", "reordered",
             "ingress_sequence_gaps", "egress_sequence_gaps",
             "identity_discrepancies", "no_ingress", "no_egress", "coverage_gaps", "long_media_gap")
    totals = Counter({key: sum(row[key] for row in rows) for key in gates})
    report = {
        "scope": "p4_bridge_wire_rtp_headers_only", "codec": codec,
        "status": "FAIL" if unowned or totals.total() else "PASS",
        "window_epoch": window, "matching_guard_s": GUARD_S, "recorder_marker_epochs": [begin[1], end[1]],
        "records": records, "unowned_in_window": unowned, "stable_directions": sum(row["stable_overlap"] for row in rows),
        "capture_timestamp_lag_limit_s": MAX_RECORD_LAG_S,
        "peak_resident_directions": peak_resident, "resident_directions_retired_before_eof": retired_before_eof,
        "totals": dict(totals), "directions": rows,
    }
    if record_marker_identity:
        report["recorder_marker_identity"] = marker_evidence
    if quiet_frames is not None:
        if not qualified_quiet or quiet_failures:
            report["status"] = "FAIL"
        report["pre_bye_quiet"] = {
            "scope": "directions_in_dialogues_fully_inside_sustained_window",
            "qualified_directions": qualified_quiet,
            "excluded_directions": len(rows) - qualified_quiet,
            "failed_directions": quiet_failures,
            "expected_frames_per_leg": quiet_frames,
            "required_quiet_ms": MIN_QUIET_S * 1000,
            "minimum_to_bye_ms": round(minimum_bye_s * 1000, 3) if math.isfinite(minimum_bye_s) else None,
            "minimum_to_delete_request_ms": round(minimum_delete_s * 1000, 3) if math.isfinite(minimum_delete_s) else None,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "A comparação cobre cabeçalhos na interface observada. "
        "Use as amostras do codec para payload; o PCAP não comprova entrega ao processo remoto."
    ))
    parser.add_argument("bridge", type=Path, help="diretório da prova SIP/NG P4")
    parser.add_argument("recorder", type=Path, help="diretório do recorder de cabeçalhos RTP")
    parser.add_argument("--record-marker-identity", action="store_true",
                        help="registra tipo de enlace e SHA-256 do quadro integral de cada marcador")
    args = parser.parse_args()
    try:
        sessions, bridge_hashes, codec_label = evidence(args.bridge)
        codec = codec_label.decode().removesuffix("/8000")
        result = json.loads((args.bridge / "result.json").read_bytes())
        measured = result["window"]
        window = (measured["start_epoch"], measured["end_epoch"])
        count, recorder_hashes, interval, capture = recorder_evidence(args.recorder)
        quiet_frames = result.get("schedule", {}).get("p4_quiet_media_frames_per_direction")
        report = audit(_iter_pcap(capture, strict_records=True), sessions, window, count, interval,
                       codec=codec, quiet_frames=quiet_frames, record_marker_identity=args.record_marker_identity)
    except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
        parser.exit(2, f"Evidência RTP inconclusiva: {error}\n")
    report["inputs_sha256"] = {"bridge": bridge_hashes, "recorder": recorder_hashes}
    print(json.dumps(report, indent=2))
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
