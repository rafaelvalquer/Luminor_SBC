#!/usr/bin/env python3
"""Concilia o RTP PCMA do canário UDP com os instantes de recepção e envio."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from hashlib import file_digest
import json
from math import ceil
from pathlib import Path
import re
import struct
import sys

LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB / "capacity/monotonic"))
sys.path.insert(0, str(LAB.parents[1] / "benchmarks/capacity-cps10/generator"))
from canary import pcap_records
from rtp_analysis import _ipv4_udp

RTP_BYTES = 172
WALL_TOLERANCE_NS = 200_000
PACKET_HEX = re.compile(rf"[0-9a-fA-F]{{{2 * RTP_BYTES}}}")
BUFFER_MAGIC = b"LURTPB1\0"
BUFFER_CAPACITY = 8192
BUFFER_HEADER = struct.Struct("<8sIIIIII")
# Examine os quatro bytes de padding em vez de descartá-los no parser.
BUFFER_RECORD = struct.Struct("<QQQIIIBBH172s4s")
BUFFER_STAGES = {1: "recv", 2: "send"}


@dataclass(frozen=True)
class Event:
    before_ns: int
    after_ns: int
    realtime_ns: int
    tid: int
    fd: int
    local_port: int | None = None

    @property
    def offset_ns(self):
        return self.realtime_ns - self.after_ns


@dataclass(frozen=True)
class WirePacket:
    realtime_ns: int
    record: int


@dataclass(frozen=True)
class MediaBatch:
    label: str
    peers: tuple[int, int]
    relays: tuple[int, int]
    count: int
    first: int


def rtp_id(packet):
    if len(packet) != RTP_BYTES or packet[0] != 0x80 or packet[1] & 127 != 8:
        raise ValueError("esperado RTP v2 PCMA com 160 bytes de áudio e cabeçalho fixo")
    return struct.unpack_from("!HII", packet, 2)


def index_event(indexed, offsets, stage, event, packet):
    if (stage not in indexed or not 0 < event.before_ns <= event.after_ns or event.realtime_ns <= 0
            or event.tid <= 0 or event.fd < 0):
        raise ValueError("campos de evento inválidos")
    rtp_id(packet)
    if packet in indexed[stage]:
        raise ValueError("evento UDP duplicado")
    indexed[stage][packet] = event
    offsets.append(event.offset_ns)


def read_tsv_events(path, indexed, offsets):
    with path.open(encoding="ascii") as events:
        for number, line in enumerate(events, 1):
            try:
                stage, before, after, realtime, tid, fd, encoded = line.rstrip("\n").split("\t")
                event = Event(*map(int, (before, after, realtime, tid, fd)))
                if not PACKET_HEX.fullmatch(encoded):
                    raise ValueError("campos de evento inválidos")
                index_event(indexed, offsets, stage, event, bytes.fromhex(encoded))
            except ValueError as error:
                raise ValueError(f"TSV de eventos, linha {number}: {error}") from error


def read_buffer_events(stream, indexed, offsets):
    header = stream.read(BUFFER_HEADER.size)
    if len(header) != BUFFER_HEADER.size:
        raise ValueError("cabeçalho do buffer UDP truncado")
    magic, version, stride, capacity, reserved, overflow, zero = BUFFER_HEADER.unpack(header)
    if (magic, version, stride, capacity, zero) != (BUFFER_MAGIC, 1, BUFFER_RECORD.size, BUFFER_CAPACITY, 0):
        raise ValueError("cabeçalho do buffer UDP inválido")
    if overflow or reserved > capacity:
        raise ValueError(f"buffer UDP excedeu a capacidade ou registrou perdas "
                         f"({reserved} reservas, flag de perda {overflow})")
    size = capacity * stride
    records = stream.read(size + 1)
    if len(records) != size:
        raise ValueError("tamanho do buffer UDP diverge da capacidade declarada")
    if any(records[reserved * stride:]):
        raise ValueError("buffer UDP contém dados além dos slots reservados")

    for slot in range(reserved):
        before, after, realtime, tid, fd, published, stage, zero, port, packet, padding = (
            BUFFER_RECORD.unpack_from(records, slot * stride)
        )
        try:
            if published != 1:
                raise ValueError("slot reservado sem publicação válida")
            if stage not in BUFFER_STAGES or zero or not port or any(padding) or max(tid, fd) >= 2**31:
                raise ValueError("campos de evento binário inválidos")
            index_event(indexed, offsets, BUFFER_STAGES[stage], Event(before, after, realtime, tid, fd, port), packet)
        except ValueError as error:
            raise ValueError(f"buffer UDP, slot {slot}: {error}") from error
    return {
        "version": version, "record_size": stride, "capacity": capacity, "reserved_slots": reserved, "overflow": overflow,
    }


def event_packets(path):
    indexed = {"recv": {}, "send": {}}
    offsets = []
    with path.open("rb") as stream:
        if stream.read(len(BUFFER_MAGIC)) == BUFFER_MAGIC:
            stream.seek(0)
            metadata = read_buffer_events(stream, indexed, offsets)
            return indexed, offsets, metadata
    read_tsv_events(path, indexed, offsets)
    return indexed, offsets, None


def media_identity(frame, udp, number, endpoints):
    src, dst, sport, dport, packet, ip_total = udp
    if (frame[12:15] != b"\x08\x00\x45" or int.from_bytes(frame[20:22], "big") & 0x3FFF
            or ip_total != 28 + RTP_BYTES or int.from_bytes(frame[38:40], "big") != 8 + RTP_BYTES):
        raise ValueError(f"PCAP registro {number}: datagrama UDP IPv4 fora do formato do canário")
    for port, address in ((sport, src), (dport, dst)):
        if not address.startswith("127.") or endpoints.setdefault(port, address) != address:
            raise ValueError(f"PCAP registro {number}: endpoint IPv4 de loopback inconsistente")
    return rtp_id(packet)


def wire_packets(path, peers, relays):
    ingress = {}
    egress = {}
    expected = {
        (peer, relay): (ingress, side)
        for side, (peer, relay) in enumerate(zip(peers, relays, strict=True))
    }
    expected.update({
        (relay, peer): (egress, 1 - side)
        for side, (peer, relay) in enumerate(zip(peers, relays, strict=True))
    })
    endpoints = {}
    records = 0
    for number, (at, frame) in enumerate(pcap_records(path, minimum=14, maximum=65535, full=True), 1):
        records = number
        udp = _ipv4_udp(frame, 1)
        if udp is None or udp[2:4] not in expected:
            continue
        _, _, sport, dport, packet, _ = udp
        media_identity(frame, udp, number, endpoints)
        packets, side = expected[sport, dport]
        if packet in packets:
            raise ValueError(f"PCAP registro {number}: conteúdo RTP duplicado na mesma etapa")
        packets[packet] = (side, WirePacket(at, number))
    return ingress, egress, endpoints, records


def summarize(values):
    ordered = sorted(values)
    return {
        "min": ordered[0],
        "p50": ordered[ceil(len(ordered) * 0.50) - 1],
        "p99": ordered[ceil(len(ordered) * 0.99) - 1],
        "max": ordered[-1],
    }


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def validate_ports(peers, relay_ports):
    if (len(peers) != 2 or len(relay_ports) not in (1, 2)
            or len(set((*peers, *relay_ports))) != len(peers) + len(relay_ports)
            or any(not 1 <= port <= 65535 for port in (*peers, *relay_ports))):
        raise ValueError("informe dois peers e uma ou duas portas relay distintas")


def reconcile_events(ingress, egress, event_log, capture_log, records):
    if capture_log is not None:
        stats = capture_log.read_text(encoding="ascii").splitlines()
        drops = [line for line in stats if line.endswith(" packets dropped by kernel")]
        captured = [line for line in stats if line.endswith(" packets captured")]
        if drops != ["0 packets dropped by kernel"] or captured != [f"{records} packets captured"]:
            raise ValueError("captura sem estatística final coerente ou com descartes")
    events, offsets, event_buffer = event_packets(event_log)
    if not ingress or any(table.keys() != ingress.keys() for table in (egress, *events.values())):
        raise ValueError("cardinalidade ou conteúdo diverge entre ingresso, recepção, envio e egresso")
    span_ns = max(offsets) - min(offsets)
    if span_ns > WALL_TOLERANCE_NS:
        raise ValueError(f"offset entre relógios variou {span_ns} ns")
    return events, span_ns, event_buffer


def measure_packets(ingress, egress, events, peers, relays, expected_per_direction):
    metrics = [defaultdict(list), defaultdict(list)]
    rows = []
    seen_ids = set()
    for packet, (side, wire_in) in ingress.items():
        egress_side, wire_out = egress[packet]
        recv, send = events["recv"][packet], events["send"][packet]
        seq, rtp_timestamp, ssrc = rtp_id(packet)
        identity = (seq, rtp_timestamp, ssrc)
        if identity in seen_ids:
            raise ValueError("identidade RTP ambígua no canário")
        seen_ids.add(identity)
        if egress_side != side:
            raise ValueError(f"perna de saída incorreta para SSRC {ssrc} sequência {seq}")
        if (recv.local_port is not None and recv.local_port != relays[side]
                or send.local_port is not None and send.local_port != relays[1 - side]):
            raise ValueError(f"porta local da sonda diverge do PCAP para SSRC {ssrc} sequência {seq}")
        if recv.after_ns > send.before_ns:
            raise ValueError(f"envio começa antes do retorno da recepção para SSRC {ssrc} sequência {seq}")
        recv_from_wire = recv.realtime_ns - wire_in.realtime_ns
        wire_from_send = wire_out.realtime_ns - (send.before_ns + send.offset_ns)
        send_from_wire = send.realtime_ns - wire_out.realtime_ns
        if (min(recv_from_wire, wire_from_send, send_from_wire) < -WALL_TOLERANCE_NS
                or wire_out.record <= wire_in.record or wire_out.realtime_ns < wire_in.realtime_ns):
            raise ValueError(f"ordem PCAP/sonda incompatível para SSRC {ssrc} sequência {seq}")
        delays = {
            "ingress_to_recv_return": recv_from_wire,
            "recv_syscall": recv.after_ns - recv.before_ns,
            "recv_return_to_send_entry": send.before_ns - recv.after_ns,
            "send_entry_to_egress": wire_from_send,
            "egress_to_send_return": send_from_wire,
            "send_syscall": send.after_ns - send.before_ns,
            "ingress_to_egress": wire_out.realtime_ns - wire_in.realtime_ns,
        }
        for stage, duration in delays.items():
            metrics[side][stage].append(duration)
        rows.append({
            "source_peer_port": peers[side], "destination_peer_port": peers[1 - side],
            "ssrc": ssrc, "sequence": seq, "rtp_timestamp": rtp_timestamp,
            "ingress_record": wire_in.record, "egress_record": wire_out.record,
            "recv_tid": recv.tid, "recv_fd": recv.fd, "send_tid": send.tid, "send_fd": send.fd,
            "delays_ns": delays,
        })
    directions = []
    for side, stages in enumerate(metrics):
        count = len(stages["ingress_to_egress"])
        if not count or expected_per_direction is not None and count != expected_per_direction:
            raise ValueError(f"quantidade de pacotes inválida na direção {peers[side]} → {peers[1 - side]}")
        directions.append({
            "source_peer_port": peers[side], "ingress_relay_port": relays[side],
            "egress_relay_port": relays[1 - side], "destination_peer_port": peers[1 - side],
            "packets": count, "delays_ns": {stage: summarize(values) for stage, values in stages.items()},
        })
    return rows, directions


def common_report(pcap, event_log, capture_log, records, endpoints, span_ns, event_buffer):
    inputs = {"pcap": digest(pcap), "events": digest(event_log)}
    if capture_log is not None:
        inputs["capture_log"] = digest(capture_log)
    report = {
        "status": "PASS",
        "inputs_sha256": inputs, "pcap_records": records, "capture_kernel_drops_verified": capture_log is not None,
        "endpoint_by_port": endpoints,
        "cross_clock_tolerance_ns": WALL_TOLERANCE_NS, "sampled_wall_clock_offset_span_ns": span_ns,
    }
    if event_buffer is not None:
        report["event_buffer"] = event_buffer
    return report


def audit(pcap, event_log, peers, relay_ports, *, capture_log=None, expected_per_direction=None):
    validate_ports(peers, relay_ports)
    if expected_per_direction is not None and expected_per_direction < 1:
        raise ValueError("a quantidade esperada por direção deve ser positiva")
    relays = relay_ports if len(relay_ports) == 2 else relay_ports * 2
    ingress, egress, endpoints, records = wire_packets(pcap, peers, relays)
    events, span_ns, event_buffer = reconcile_events(ingress, egress, event_log, capture_log, records)
    rows, directions = measure_packets(ingress, egress, events, peers, relays, expected_per_direction)
    report = common_report(pcap, event_log, capture_log, records, endpoints, span_ns, event_buffer)
    report.update(scope="canary_ipv4_loopback_pcma", expected_packets_per_direction=expected_per_direction,
                  directions=directions, packets=rows)
    return report


def lifecycle_manifest(batches):
    if not batches:
        raise ValueError("informe as fases do ciclo de vida")
    manifest = []
    labels = set()
    ordinals = set()
    for batch in batches:
        try:
            label = batch["label"]
            peers, relays = tuple(batch["peer_ports"]), tuple(batch["relay_ports"])
            count, first = batch["expected_per_direction"], batch["first_ordinal"]
            if (not isinstance(label, str) or not label or label in labels
                    or any(type(port) is not int for port in (*peers, *relays))
                    or len(relays) != 2 or type(count) is not int or type(first) is not int
                    or count < 1 or first < 0 or first + count > 65536):
                raise ValueError("definição de fase inválida")
            validate_ports(peers, relays)
            current = range(first, first + count)
            if not ordinals.isdisjoint(current):
                raise ValueError("fases com ordinais sobrepostos")
            if len(ordinals) + count > BUFFER_CAPACITY // 4:
                raise ValueError("fases excedem a capacidade do buffer UDP")
        except (KeyError, TypeError) as error:
            raise ValueError("definição de fase inválida") from error
        labels.add(label)
        ordinals.update(current)
        manifest.append(MediaBatch(label, peers, relays, count, first))
    return manifest


def lifecycle_wire_packets(path, manifest):
    expected = {}
    known_pairs = set()
    for index, batch in enumerate(manifest):
        known_pairs.update(zip(batch.peers, batch.relays, strict=True))
        known_pairs.update(zip(batch.relays, batch.peers, strict=True))
        for ordinal in range(batch.first, batch.first + batch.count):
            for side in (0, 1):
                identity = ((65530 + ordinal) & 0xFFFF, (0xFFFFFF00 + 160 * ordinal) & 0xFFFFFFFF,
                            0x50433600 + side)
                expected[identity] = (index, side)

    phases = [({}, {}) for _ in manifest]
    ingress = {}
    egress = {}
    endpoints = {}
    records = 0
    for number, (at, frame) in enumerate(pcap_records(path, minimum=14, maximum=65535, full=True), 1):
        records = number
        udp = _ipv4_udp(frame, 1)
        if udp is None:
            continue
        _, _, sport, dport, packet, _ = udp
        resembles_pcma = len(packet) >= 12 and packet[0] >> 6 == 2 and packet[1] & 127 == 8
        if (sport, dport) not in known_pairs and not resembles_pcma:
            continue
        identity = media_identity(frame, udp, number, endpoints)
        if identity not in expected:
            raise ValueError(f"PCAP registro {number}: identidade RTP sem fase prevista")
        index, side = expected[identity]
        batch = manifest[index]
        if (sport, dport) == (batch.peers[side], batch.relays[side]):
            global_packets, phase_packets = ingress, phases[index][0]
        elif (sport, dport) == (batch.relays[1 - side], batch.peers[1 - side]):
            global_packets, phase_packets = egress, phases[index][1]
        else:
            raise ValueError(f"PCAP registro {number}: tupla RTP incorreta para fase {batch.label!r}")
        if packet in global_packets:
            raise ValueError(f"PCAP registro {number}: conteúdo RTP duplicado na mesma etapa")
        record = (side, WirePacket(at, number))
        global_packets[packet] = record
        phase_packets[packet] = record

    return ingress, egress, phases, endpoints, records


def audit_lifecycle(pcap, event_log, batches, *, capture_log):
    if capture_log is None:
        raise ValueError("o ciclo de vida exige o log final de captura")
    manifest = lifecycle_manifest(batches)
    ingress, egress, phases, endpoints, records = lifecycle_wire_packets(pcap, manifest)
    events, span_ns, event_buffer = reconcile_events(ingress, egress, event_log, capture_log, records)
    if event_buffer is None:
        raise ValueError("o ciclo de vida exige um buffer com porta local por evento")

    packets = []
    batch_reports = []
    last_egress = 0
    last_egress_realtime = 0
    last_send_after = 0
    for batch, (phase_in, phase_out) in zip(manifest, phases, strict=True):
        rows, directions = measure_packets(phase_in, phase_out, events, batch.peers, batch.relays, batch.count)
        first_ingress = min(row["ingress_record"] for row in rows)
        if first_ingress <= last_egress:
            raise ValueError(f"ordem PCAP incompatível entre fases antes de {batch.label!r}")
        first_ingress_realtime = min(wire.realtime_ns for _, wire in phase_in.values())
        if first_ingress_realtime < last_egress_realtime:
            raise ValueError(f"relógio PCAP retrocede entre fases antes de {batch.label!r}")
        first_recv_before = min(events["recv"][packet].before_ns for packet in phase_in)
        if first_recv_before < last_send_after:
            raise ValueError(f"relógio monotônico da sonda retrocede entre fases antes de {batch.label!r}")
        last_egress = max(row["egress_record"] for row in rows)
        last_egress_realtime = max(wire.realtime_ns for _, wire in phase_out.values())
        last_send_after = max(events["send"][packet].after_ns for packet in phase_out)
        for row in rows:
            side = batch.peers.index(row["source_peer_port"])
            row.update(batch=batch.label, ingress_relay_port=batch.relays[side],
                       egress_relay_port=batch.relays[1 - side])
        packets.extend(rows)
        batch_reports.append({
            "label": batch.label, "first_ordinal": batch.first,
            "expected_packets_per_direction": batch.count, "packets": len(rows), "directions": directions,
            "first_ingress_record": first_ingress, "last_egress_record": last_egress,
            "first_ingress_realtime_ns": first_ingress_realtime, "last_egress_realtime_ns": last_egress_realtime,
            "first_recv_before_ns": first_recv_before, "last_send_after_ns": last_send_after,
        })
    report = common_report(pcap, event_log, capture_log, records, endpoints, span_ns, event_buffer)
    report.update(scope="canary_ipv4_loopback_pcma_lifecycle", batches=batch_reports, packets=packets)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("events", type=Path)
    parser.add_argument("--peer-port", type=int, action="append", required=True)
    parser.add_argument("--relay-port", type=int, action="append", required=True,
                        help="uma porta comum ou duas na ordem dos peers")
    parser.add_argument("--capture-log", type=Path, help="stderr do tcpdump encerrado")
    parser.add_argument("--expected-per-direction", type=int)
    args = parser.parse_args()
    try:
        report = audit(args.pcap, args.events, args.peer_port, args.relay_port,
                       capture_log=args.capture_log, expected_per_direction=args.expected_per_direction)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
