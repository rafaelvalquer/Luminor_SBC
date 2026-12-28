"""Cruza datagramas completos de SIP, NG e RTP em duas capturas do canário."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
from itertools import groupby
import json
from pathlib import Path
import socket
from statistics import median_low
import struct
import sys

from canary import monotonic_records, pcap_records

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "multi-instance"))
from bridge_capture import read_ng, sip_values


MIN_FRAME = 42
MAX_FRAME = 8192
MAX_PACKETS = 50_000
# Bridge c500 a 10 CAPS por 30 minutos projeta cerca de 324 mil datagramas de controle.
MAX_CONTROL_PACKETS = 400_000
MAX_CONTROL_BYTES = 256 * 1024**2
CONTROL_MAGIC = b"LMRCTL1\n"
CONTROL_SBC_IP = "192.168.56.20"
CONTROL_SIP_PORT = 5060
NG_COMMANDS = {b"offer", b"answer", b"delete"}


@dataclass(frozen=True)
class Datagram:
    src: str
    dst: str
    sport: int
    dport: int
    payload: bytes


def parse_udp(frame):
    if len(frame) < MIN_FRAME or frame[12:14] != b"\x08\x00" or frame[14] >> 4 != 4 or frame[23] != 17:
        raise ValueError("esperado datagrama IPv4/UDP em Ethernet")
    network_size, _, fragment = struct.unpack_from("!HHH", frame, 16)
    udpoff = 14 + 4 * (frame[14] & 15)
    if fragment & 0x3FFF or network_size != len(frame) - 14 or not 34 <= udpoff <= len(frame) - 8:
        raise ValueError("datagrama IPv4 fragmentado, truncado ou com comprimento inválido")
    sport, dport, length = struct.unpack_from("!HHH", frame, udpoff)
    if length != len(frame) - udpoff:
        raise ValueError("comprimento UDP divergente do datagrama IPv4")
    return Datagram(socket.inet_ntoa(frame[26:30]), socket.inet_ntoa(frame[30:34]),
                    sport, dport, frame[udpoff + 8:])


def index_records(records, label, *, limit=MAX_PACKETS):
    indexed = {}
    for position, (timestamp, frame) in enumerate(records, 1):
        if position > limit or timestamp <= 0:
            raise ValueError(f"{label}: limite de registros ou timestamp inválido")
        if frame in indexed:
            identity = hashlib.sha256(frame).hexdigest()
            raise ValueError(f"{label}: identidade ambígua para datagrama SHA-256 {identity}")
        indexed[frame] = (timestamp, position)
    return indexed


def control_records(path):
    record = struct.Struct("<QI")
    with path.open("rb") as trace:
        if trace.read(len(CONTROL_MAGIC)) != CONTROL_MAGIC:
            raise ValueError("assinatura inválida na captura binária de controle")
        while len(header := trace.read(record.size)) == record.size:
            timestamp, captured = record.unpack(header)
            if (timestamp, captured) == (0, 0):
                footer = trace.read(8)
                if len(footer) == 8 and struct.unpack("<Q", footer)[0] == 0 and not trace.read(1):
                    return
                raise ValueError("captura de controle com descartes ou rodapé inválido")
            if not timestamp or not MIN_FRAME <= captured <= MAX_FRAME:
                raise ValueError("timestamp ou comprimento inválido na captura de controle")
            frame = trace.read(captured)
            if len(frame) != captured:
                raise ValueError("datagrama truncado na captura binária de controle")
            yield timestamp, frame
        raise ValueError("captura binária de controle sem rodapé")


def parser_sip(payload):
    first = payload.split(b"\r\n", 1)[0].split()
    if len(first) < 3 or first[0] != b"SIP/2.0" and first[-1] != b"SIP/2.0":
        raise ValueError("datagrama na porta SIP sem linha inicial válida")
    ids, cseq = sip_values(payload, rb"Call-ID|i"), sip_values(payload, b"CSeq")
    if len(ids) != 1 or len(cseq) != 1:
        raise ValueError("SIP sem Call-ID ou CSeq inequívoco")
    fields = cseq[0].split()
    if len(fields) != 2 or not fields[0].isdigit():
        raise ValueError("CSeq SIP inválido")
    if first[0] == b"SIP/2.0":
        return ids[0], int(fields[0]), fields[1], int(first[1])
    if first[0] != fields[1]:
        raise ValueError("método SIP divergente de CSeq")
    return ids[0], int(fields[0]), fields[1], None


def protocol_details(records, sbc_ip, sip_port, ng_ports, rtp_pt, require_reinvite, marker_ports=None):
    totals, methods, ng_commands = Counter(), Counter(), Counter()
    invites = defaultdict(set)
    ng_requests, ng_replies = {}, {}
    ingress, egress = Counter(), Counter()
    markers, ng_by_port = defaultdict(list), defaultdict(Counter)
    for timestamp, frame in records:
        row = parse_udp(frame)
        ports = {row.sport, row.dport}
        if sip_port in ports and sbc_ip in (row.src, row.dst):
            totals["sip"] += 1
            callid, cseq, method, reply = parser_sip(row.payload)
            if reply is None and method == b"INVITE":
                invites[callid].add(cseq)
            methods[(method, reply)] += 1
        elif row.src == row.dst == "127.0.0.1" and ports & ng_ports:
            totals["ng"] += 1
            if len(ports & ng_ports) != 1:
                raise ValueError("portas NG ambíguas")
            cookie, body = read_ng(row.payload)
            if row.dport in ng_ports:
                if body.get(b"command") in NG_COMMANDS:
                    key = row.dport, row.sport, cookie
                    if key in ng_requests:
                        raise ValueError("pedido NG relevante com cookie reutilizado")
                    ng_requests[key] = timestamp, body[b"command"]
            else:
                key = row.sport, row.dport, cookie
                if key in ng_requests:
                    if key in ng_replies:
                        raise ValueError("resposta NG relevante com cookie reutilizado")
                    ng_replies[key] = timestamp, body.get(b"result")
        elif marker_ports is not None:
            if row.src != row.dst or row.dst != "127.0.0.1" or row.dport not in marker_ports:
                raise ValueError("datagrama fora da captura seletiva SIP/NG/marcadores")
            totals["marker"] += 1
            markers[row.dport].append(timestamp)
        elif sbc_ip in (row.src, row.dst) and len(row.payload) >= 4 and row.payload[0] >> 6 == 2:
            packet_type = row.payload[1]
            if packet_type & 0x7F != rtp_pt and 192 <= packet_type <= 223:
                totals["rtcp"] += 1
                continue
            if len(row.payload) < 12 or packet_type & 0x7F != rtp_pt:
                raise ValueError("RTP com tipo de payload diferente do perfil do canário")
            totals["rtp"] += 1
            if row.dst == sbc_ip and row.src != sbc_ip:
                ingress[row.src] += 1
            elif row.src == sbc_ip and row.dst != sbc_ip:
                egress[row.dst] += 1
            else:
                raise ValueError("RTP sem direção SBC inequívoca")
        else:
            totals["other"] += 1

    for key, (timestamp, command) in ng_requests.items():
        reply_time, result = ng_replies.get(key, (0, None))
        if result != b"ok" or reply_time <= timestamp:
            raise ValueError(f"NG {command.decode()}: ausência de ACK ok em ordem monotônica")
        ng_commands[command] += 1
        ng_by_port[key[0]][command] += 1
    reinvites = sum(len(sequences) > 1 for sequences in invites.values())
    if not all(methods[key] for key in ((b"INVITE", None), (b"INVITE", 200), (b"BYE", None), (b"BYE", 200))):
        raise ValueError("SIP sem evidência de INVITE/200 e BYE/200")
    if require_reinvite and not reinvites:
        raise ValueError("SIP sem re-INVITE em um diálogo identificado")
    if not all(ng_commands[command] for command in NG_COMMANDS):
        raise ValueError("NG sem offer, answer e delete confirmados")
    details = {
        "packets_by_protocol": dict(totals),
        "sip": {"invite_requests": methods[b"INVITE", None], "invite_ok": methods[b"INVITE", 200],
                "bye_requests": methods[b"BYE", None], "bye_ok": methods[b"BYE", 200],
                "dialogs_with_reinvite": reinvites},
        "ng": {command.decode(): count for command, count in sorted(ng_commands.items())},
    }
    if marker_ports is None:
        if ingress.keys() != egress.keys() or len(ingress) < 2:
            raise ValueError("RTP sem mídia bidirecional comprovada para pelo menos dois peers")
        details["rtp"] = {"ingress": dict(ingress), "egress": dict(egress)}
    else:
        if not all(all(ng_by_port[port][command] for command in NG_COMMANDS) for port in ng_ports):
            raise ValueError("captura de controle sem offer, answer e delete confirmados em cada porta NG declarada")
        if markers.keys() != marker_ports:
            raise ValueError("captura de controle sem marcador em cada porta declarada")
        details["scope"] = "sip_ng_control_only"
        details["ng_by_port"] = {
            str(port): {command.decode(): count for command, count in sorted(counts.items())}
            for port, counts in sorted(ng_by_port.items())
        }
        details["markers"] = {
            str(port): {"count": len(timestamps), "first_monotonic_ns": timestamps[0],
                        "last_monotonic_ns": timestamps[-1]}
            for port, timestamps in sorted(markers.items())
        }
    return details


def independent_rtp_ties(records, mono, pcap, sbc_ip, sip_port, rtp_pt):
    ties = []
    for timestamp, group in groupby(records, key=lambda record: record[0]):
        frames = [frame for _, frame in group]
        if len(frames) < 2:
            continue
        directions, tuples, ssrcs, members = set(), set(), set(), []
        for frame in frames:
            row = parse_udp(frame)
            from_sbc, to_sbc = row.src == sbc_ip, row.dst == sbc_ip
            payload = row.payload
            if (from_sbc == to_sbc or sip_port in (row.sport, row.dport) or len(payload) < 12
                    or payload[0] >> 6 != 2 or 192 <= payload[1] <= 223 or (payload[1] & 0x7F) != rtp_pt):
                raise ValueError("empate monotônico contém datagrama que não é RTP elegível")
            header_size = 12 + 4 * (payload[0] & 15)
            if payload[0] & 0x10:
                if len(payload) < header_size + 4:
                    raise ValueError("empate monotônico com extensão RTP truncada")
                words, = struct.unpack_from("!H", payload, header_size + 2)
                header_size += 4 + 4 * words
            padding = payload[-1] if payload[0] & 0x20 else 0
            if header_size + padding > len(payload) or (payload[0] & 0x20 and padding == 0):
                raise ValueError("empate monotônico com cabeçalho ou padding RTP inválido")
            frame_tuple = (row.src, row.sport, row.dst, row.dport)
            sequence, rtp_timestamp, ssrc = struct.unpack_from("!HII", payload, 2)
            directions.add("egress" if from_sbc else "ingress")
            tuples.add(frame_tuple)
            ssrcs.add(ssrc)
            members.append({"tuple": frame_tuple, "ssrc": ssrc, "sequence": sequence,
                            "rtp_timestamp": rtp_timestamp, "monotonic_record": mono[frame][1],
                            "pcap_record": pcap[frame][1]})
        # A group on one side of the SBC cannot contain a causal ingress/egress pair.
        if len(directions) != 1:
            raise ValueError("empate monotônico entre ingresso e egresso RTP")
        if len(tuples) != len(frames) or len(ssrcs) != len(frames):
            raise ValueError("empate monotônico com tupla ou SSRC RTP repetido")
        ties.append({"monotonic_ns": timestamp, "direction": directions.pop(),
                     "causal_order": "not_inferred", "packets": members})
    return ties


def independent_sip_ties(records, sbc_ip, sip_port, peers):
    ties = []
    for timestamp, group in groupby(records, key=lambda record: record[0]):
        frames = [frame for _, frame in group]
        if len(frames) < 2:
            continue
        members = []
        shards = set()
        identities = set()
        for frame in frames:
            row = parse_udp(frame)
            if (row.sport != sip_port or row.dport != sip_port
                    or (row.src == sbc_ip) == (row.dst == sbc_ip)):
                raise ValueError("empate monotônico contém tráfego fora da sinalização SIP por shard")
            peer = row.dst if row.src == sbc_ip else row.src
            if peer not in peers or peers[peer] in shards:
                raise ValueError("empate SIP sem shards independentes identificados")
            call, _, _, _ = parser_sip(row.payload)
            call_ids = {call, *sip_values(row.payload, b"X-Luminor-Inbound-Call-ID")}
            if identities & call_ids:
                raise ValueError("empate SIP entre datagramas com identificador de diálogo compartilhado")
            identities.update(call_ids)
            shards.add(peers[peer])
            members.append({"shard": peers[peer], "peer": peer, "frame_sha256": hashlib.sha256(frame).hexdigest()})
        ties.append({"monotonic_ns": timestamp, "causal_order": "not_inferred", "packets": members})
    return ties


def ng_ping_flow(row, ng_ports):
    if row.src != "127.0.0.1" or row.dst != "127.0.0.1":
        return None
    if row.dport in ng_ports and row.sport not in ng_ports:
        return row.dport, row.sport, "ping"
    if row.sport in ng_ports and row.dport not in ng_ports:
        return row.sport, row.dport, "pong"
    return None


def independent_ng_ping_ties(records, mono, pcap, ng_ports):
    bodies = {
        "ping": {b"d7:command4:pinge", b'{"command":"ping"}'},
        "pong": {b"d6:result4:ponge", b'{"result":"pong"}'},
    }
    keys = set()
    ties = []
    for timestamp, group in groupby(records, key=lambda record: record[0]):
        frames = [frame for _, frame in group]
        if len(frames) < 2:
            continue
        ports, members = set(), []
        for frame in frames:
            row = parse_udp(frame)
            flow = ng_ping_flow(row, ng_ports)
            if flow is None:
                raise ValueError("empate monotônico contém datagrama que não é ping/pong NG")
            port, peer, direction = flow
            cookie, _, body = row.payload.partition(b" ")
            if not cookie or body not in bodies[direction]:
                raise ValueError("empate monotônico contém datagrama que não é ping/pong NG")
            if port in ports:
                raise ValueError("empate NG entre datagramas da mesma instância")
            ports.add(port)
            keys.add((port, peer, cookie))
            members.append({"ng_port": port, "client_port": peer, "direction": direction,
                            "monotonic_record": mono[frame][1], "pcap_record": pcap[frame][1]})
        ties.append({"monotonic_ns": timestamp, "causal_order": "not_inferred", "packets": members})

    if not keys:
        return ties
    sockets = {key[:2] for key in keys}
    exchanges = defaultdict(list)
    for timestamp, frame in records:
        row = parse_udp(frame)
        flow = ng_ping_flow(row, ng_ports)
        if flow is None or flow[:2] not in sockets:
            continue
        port, peer, direction = flow
        cookie, _, body = row.payload.partition(b" ")
        key = (port, peer, cookie)
        if key in keys:
            exchanges[key].append((timestamp, direction if body in bodies[direction] else None))
    for key in keys:
        exchange = exchanges[key]
        if (len(exchange) != 2 or exchange[0][1] != "ping" or exchange[1][1] != "pong"
                or exchange[0][0] >= exchange[1][0]):
            raise ValueError("empate NG exige um único ping e pong em ordem monotônica")
    return ties


def verify(directory, *, sbc_ip, sip_port, ng_ports, rtp_pt, require_reinvite=False,
           allow_independent_rtp_ties=False, control_only=False, marker_ports=None, independent_sip_peers=None,
           allow_independent_ng_ping_ties=False):
    if independent_sip_peers is not None and (not control_only or len(set(independent_sip_peers.values())) < 2):
        raise ValueError("empates SIP exigem captura seletiva e pelo menos dois shards conhecidos")
    if allow_independent_ng_ping_ties and (not control_only or independent_sip_peers is not None):
        raise ValueError("empates ping/pong NG exigem captura seletiva e política exclusiva")
    if control_only:
        if (allow_independent_rtp_ties or sbc_ip != CONTROL_SBC_IP or sip_port != CONTROL_SIP_PORT
                or not marker_ports or len(marker_ports) > 16 or not ng_ports or len(ng_ports) > 32
                or marker_ports & ng_ports or CONTROL_SIP_PORT in (marker_ports | ng_ports)
                or any(not 0 < port <= 65535 for port in marker_ports | ng_ports)):
            raise ValueError("configuração incompatível com o perfil seletivo SIP/NG/marcadores")
    elif marker_ports is not None:
        raise ValueError("portas de marcador exigem --control-only")
    trace = directory / ("monotonic.bin" if control_only else "monotonic.log")
    wall, tcp_log = (directory / name for name in ("wall.pcap", "tcpdump.log"))
    if "0 packets dropped by kernel" not in tcp_log.read_text(encoding="ascii").splitlines():
        raise ValueError("tcpdump sem estatística final ou com descartes")
    if control_only and any(path.stat().st_size > MAX_CONTROL_BYTES for path in (trace, wall)):
        raise ValueError("captura de controle acima do limite de bytes")
    reader = control_records(trace) if control_only else monotonic_records(trace, minimum=MIN_FRAME, maximum=MAX_FRAME)
    limit = MAX_CONTROL_PACKETS if control_only else MAX_PACKETS
    mono = index_records(reader, "monotônico", limit=limit)
    pcap = index_records(pcap_records(wall, minimum=MIN_FRAME, maximum=MAX_FRAME, full=True), "PCAP", limit=limit)
    if mono.keys() != pcap.keys():
        raise ValueError(f"capturas sem par exato: {len(mono.keys() - pcap.keys())} só no monotônico e "
                         f"{len(pcap.keys() - mono.keys())} só no PCAP")
    records = sorted(((value[0], frame) for frame, value in mono.items()), key=lambda record: record[0])
    has_ties = len({timestamp for timestamp, _ in records}) != len(records)
    ties_allowed = allow_independent_rtp_ties or independent_sip_peers is not None or allow_independent_ng_ping_ties
    if not records or (has_ties and not ties_allowed):
        raise ValueError("sem ordem monotônica estrita entre datagramas")
    tie_report = {}
    if allow_independent_rtp_ties:
        tie_report["independent_rtp_ties"] = independent_rtp_ties(records, mono, pcap, sbc_ip, sip_port, rtp_pt)
    if independent_sip_peers is not None:
        tie_report["independent_sip_ties"] = independent_sip_ties(records, sbc_ip, sip_port, independent_sip_peers)
    if allow_independent_ng_ping_ties:
        tie_report["independent_ng_ping_ties"] = independent_ng_ping_ties(records, mono, pcap, ng_ports)
    # PCAP keeps its original physical order and timestamps, including any recuos.
    times = [timestamp for timestamp, _ in pcap.values()]
    offsets = defaultdict(list)
    origin = records[0][0]
    for timestamp, frame in records:
        offsets[(timestamp - origin) // 10**9].append(pcap[frame][0] - timestamp)
    medians = [(second, median_low(values)) for second, values in sorted(offsets.items()) if len(values) >= 5]
    shifts = [{"before_second": old_second, "after_second": new_second, "change_ns": new - old}
              for (old_second, old), (new_second, new) in zip(medians, medians[1:])
              if new_second == old_second + 1 and abs(new - old) >= 250_000]
    hashes = {}
    for path in (trace, wall, tcp_log):
        with path.open("rb") as source:
            hashes[path.name] = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "status": "PASS",
        "packets": len(records),
        "span_monotonic_ns": records[-1][0] - records[0][0],
        "capture_realtime_backsteps": sum(right < left for left, right in zip(times, times[1:])),
        "sampled_realtime_offset_shifts": shifts,
        **tie_report,
        **protocol_details(records, sbc_ip, sip_port, ng_ports, rtp_pt, require_reinvite, marker_ports),
        "inputs_sha256": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--sbc-ip", default="192.168.56.20")
    parser.add_argument("--sip-port", type=int, default=5060)
    parser.add_argument("--ng-port", type=int, action="append", required=True)
    parser.add_argument("--control-only", action="store_true", help="verifica somente o sidecar binário SIP/NG")
    parser.add_argument("--marker-port", type=int, action="append",
                        help="porta UDP de destino para marcador de loopback, requer --control-only")
    parser.add_argument("--rtp-pt", type=int, default=8)
    parser.add_argument("--require-reinvite", action="store_true")
    parser.add_argument("--allow-independent-rtp-ties", action="store_true",
                        help="admite empates somente entre fluxos RTP independentes no mesmo lado do SBC")
    parser.add_argument("--allow-independent-ng-ping-ties", action="store_true",
                        help="admite empates somente entre trocas ping/pong NG de instâncias distintas")
    args = parser.parse_args()
    ports = [args.sip_port, *args.ng_port, *(args.marker_port or ())]
    if not all(0 < port <= 65535 for port in ports) or not 0 <= args.rtp_pt <= 127:
        parser.error("porta ou tipo de payload fora da faixa")
    try:
        report = verify(args.directory, sbc_ip=args.sbc_ip, sip_port=args.sip_port,
                        ng_ports=set(args.ng_port), rtp_pt=args.rtp_pt,
                        require_reinvite=args.require_reinvite,
                        allow_independent_rtp_ties=args.allow_independent_rtp_ties,
                        allow_independent_ng_ping_ties=args.allow_independent_ng_ping_ties,
                        control_only=args.control_only,
                        marker_ports=set(args.marker_port) if args.marker_port is not None else None)
    except (OSError, ValueError, IndexError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
