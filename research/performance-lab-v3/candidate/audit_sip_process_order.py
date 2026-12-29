#!/usr/bin/env python3
"""Correlaciona a ordem SIP/NG no processo com as capturas BPF e de parede."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import partial
import hashlib
import ipaddress
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "capacity/monotonic"))
from protocol_canary import (
    CONTROL_SBC_IP,
    CONTROL_SIP_PORT,
    MAX_CONTROL_BYTES,
    MAX_CONTROL_PACKETS,
    Datagram,
    MAX_FRAME,
    MIN_FRAME,
    control_records,
    index_records,
    parse_udp,
    parser_sip,
    read_ng,
    sip_values,
)
from bridge_capture import media_address
from canary import pcap_records

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from scenarios import CODEC_PROFILE


NG_PORTS = range(22250, 22254)
COMMANDS = {b"offer", b"answer"}
LOOPBACK = "127.0.0.1"


@dataclass(frozen=True)
class Event:
    packet: Datagram
    pid: int
    tid: int
    start: int
    end: int


@dataclass(frozen=True)
class Capture:
    packet: Datagram
    stamp: int
    position: int
    wall_stamp: int | None = None


@dataclass(frozen=True)
class SIP:
    capture: Capture
    peer: tuple[str, int]
    call: bytes
    seq: int
    link: bytes | None

    @property
    def identity(self):
        return (*self.peer, self.call, self.seq)


def positive_number(value, maximum):
    return type(value) is int and 0 < value <= maximum


def read_process(path):
    if path.stat().st_size > MAX_CONTROL_BYTES:
        raise ValueError("rastreio do processo excede o limite de bytes")
    events = []
    with path.open("rb") as stream:
        for line, raw in enumerate(stream, 1):
            if not raw.endswith(b"\n") or line > MAX_CONTROL_PACKETS:
                raise ValueError("rastreio do processo incompleto ou acima do limite")
            row = json.loads(raw)
            if not isinstance(row, dict):
                raise ValueError(f"evento de processo inválido na linha {line}")
            pid, tid = row["pid"], row["tid"]
            start, end = row["start_ns"], row["end_ns"]
            local, peer = row["local_port"], row["peer_port"]
            if (not all(positive_number(v, 2**31 - 1) for v in (pid, tid))
                    or not all(positive_number(v, 2**64 - 1) for v in (start, end))
                    or end < start
                    or not all(positive_number(v, 65535) for v in (local, peer))):
                raise ValueError(f"identidade, portas ou relógio inválidos na linha {line}")
            if not isinstance(row["peer_ip"], str) or not isinstance(row["payload_hex"], str):
                raise ValueError(f"datagrama de processo inválido na linha {line}")
            addr = str(ipaddress.IPv4Address(row["peer_ip"]))
            payload = bytes.fromhex(row["payload_hex"])
            if not payload or payload.hex() != row["payload_hex"].lower() or len(payload) > 8150:
                raise ValueError(f"payload inválido na linha {line}")
            kind = row["kind"]
            if kind == "sip_send" and local == peer == CONTROL_SIP_PORT and addr != CONTROL_SBC_IP:
                packet = Datagram(CONTROL_SBC_IP, addr, local, peer, payload)
            elif addr == LOOPBACK and peer in NG_PORTS and local not in NG_PORTS:
                if kind == "ng_send":
                    packet = Datagram(addr, addr, local, peer, payload)
                elif kind == "ng_recv":
                    packet = Datagram(addr, addr, peer, local, payload)
                else:
                    raise ValueError(f"tipo de evento NG inválido na linha {line}")
            else:
                raise ValueError(f"evento fora da topologia Bridge P4 na linha {line}")
            events.append(Event(packet, pid, tid, start, end))
    return events


def read_capture(path, wall_path=None):
    if path.stat().st_size > MAX_CONTROL_BYTES:
        raise ValueError("captura BPF excede o limite de bytes")
    wall = None
    if wall_path is not None:
        if wall_path.stat().st_size > MAX_CONTROL_BYTES:
            raise ValueError("PCAP de controle excede o limite de bytes")
        wall = index_records(
            pcap_records(wall_path, minimum=MIN_FRAME, maximum=MAX_FRAME, full=True),
            "PCAP de controle", limit=MAX_CONTROL_PACKETS,
        )
    rows = []
    for i, (stamp, frame) in enumerate(control_records(path), 1):
        if i > MAX_CONTROL_PACKETS:
            raise ValueError("captura BPF excede o limite de registros")
        wall_stamp = None
        if wall is not None:
            match = wall.pop(frame, None)
            if match is None:
                raise ValueError("trama BPF sem par exato no PCAP de controle")
            wall_stamp, _ = match
        rows.append(Capture(parse_udp(frame), stamp, i, wall_stamp))
    if wall:
        raise ValueError("tramas do PCAP de controle sem correspondência no BPF")
    return rows


def classify(rows):
    requests = defaultdict(list)
    responses = defaultdict(list)
    sip = defaultdict(dict)
    for row in rows:
        p = row.packet
        if p.src == p.dst == LOOPBACK:
            if p.sport in NG_PORTS and p.dport in NG_PORTS:
                raise ValueError("direção NG ambígua")
            if p.dport in NG_PORTS:
                cookie, body = read_ng(p.payload)
                if body.get(b"command") in COMMANDS:
                    requests[p.sport, p.dport, cookie].append((row, body))
            elif p.sport in NG_PORTS:
                cookie, body = read_ng(p.payload)
                responses[p.dport, p.sport, cookie].append((row, body))
        elif p.sport == p.dport == CONTROL_SIP_PORT and CONTROL_SBC_IP in (p.src, p.dst):
            call, cseq, method, status = parser_sip(p.payload)
            if method != b"INVITE" or status not in (None, 200):
                continue
            _, separator, body = p.payload.partition(b"\r\n\r\n")
            if not separator or not body:
                raise ValueError("INVITE ou 200 de INVITE sem SDP")
            outbound = p.src == CONTROL_SBC_IP
            if isinstance(row, Capture):
                links = sip_values(p.payload, b"X-Luminor-Inbound-Call-ID")
                if len(links) > 1 or outbound and not links:
                    raise ValueError("vínculo SIP ausente ou ambíguo")
                peer = (p.dst, p.dport) if outbound else (p.src, p.sport)
                msg = SIP(row, peer, call, cseq, links[0] if links else None)
                # Repetições de entrada idênticas identificam a mesma perna.
                key = outbound, status, body.rstrip(b"\r\n"), msg.link
                sip[key].setdefault(p, msg)
    return requests, responses, sip


def one(items, message):
    if len(items) != 1:
        raise ValueError(message)
    return next(iter(items))


def sdp(body):
    value = body.get(b"sdp")
    if not isinstance(value, bytes) or not value:
        raise ValueError("operação NG sem SDP")
    return value.rstrip(b"\r\n")


def audit_rows(events, captured, *, codec="PCMA"):
    profile = CODEC_PROFILE[codec]
    rtpmap = profile["rtpmap"] if codec == "G729" else None
    media = partial(media_address, payload_type=profile["pt"], rtpmap=rtpmap)
    requests, responses, _ = classify(events)
    captured_requests, captured_responses, sip = classify(captured)
    if not requests or requests.keys() != captured_requests.keys():
        raise ValueError("cobertura de OFFER/ANSWER diverge entre processo e BPF")

    # Atribuir timestamps BPF somente a datagramas de identidade exata e única.
    wires = defaultdict(list)
    for row in captured:
        wires[row.packet].append(row)
    process = defaultdict(list)
    for event in events:
        process[event.packet].append(event)
    outgoing = {packet for key, group in sip.items() if key[0] for packet in group}
    sip_out = Counter({packet: len(wires[packet]) for packet in outgoing})
    traced_sip = Counter()
    for event in events:
        packet = event.packet
        if packet.src == CONTROL_SBC_IP:
            _, _, method, status = parser_sip(packet.payload)
            if method == b"INVITE" and status in (None, 200):
                traced_sip[packet] += 1
    if sip_out != traced_sip:
        raise ValueError("cobertura de envios SIP diverge entre processo e BPF")
    claims = {}
    pairs = defaultdict(dict)
    for key, rows in requests.items():
        request, body = one(rows, "OFFER/ANSWER repetido no mesmo socket")
        ack, reply = one(responses.get(key, ()), "OFFER/ANSWER sem ACK único no processo")
        if reply.get(b"result") != b"ok" or (request.pid, request.tid) != (ack.pid, ack.tid):
            raise ValueError("ACK NG não foi confirmado no TID da operação")
        command = body[b"command"]
        call = body.get(b"call-id")
        if not isinstance(call, bytes) or not call:
            raise ValueError("operação NG sem identidade de sessão")
        status = None if command == b"offer" else 200
        original, rewritten = sdp(body), sdp(reply)
        original_ip, _ = media(original)
        rewritten_ip, _ = media(rewritten)
        if rewritten_ip != CONTROL_SBC_IP:
            raise ValueError("SDP reescrito fora do SBC")
        origin = one([msg for msg in sip.get((False, status, original, None), {}).values()
                      if msg.peer[0] == original_ip], "SDP NG original sem perna SIP inequívoca")
        target = one(list(sip.get((True, status, rewritten, origin.call), {}).values()),
                     "SDP NG reescrito sem perna SIP vinculada inequívoca")
        if origin.call == target.call or origin.peer == target.peer:
            raise ValueError("pernas SIP não são independentes")
        send = one(process[target.capture.packet], "envio SIP não comprovado uma única vez no processo")
        if (request.pid, request.tid) != (send.pid, send.tid) or not request.end < ack.start <= ack.end < send.start:
            raise ValueError("ordem de processo não comprova pedido, retorno do ACK e envio SIP")
        if target.capture.packet in claims:
            raise ValueError("mesmo datagrama SIP vinculado a várias operações NG")
        pair = (origin.identity, target.identity) if command == b"offer" else (target.identity, origin.identity)
        if command in pairs[pair]:
            raise ValueError("operação NG duplicada no mesmo par SIP")
        pairs[pair][command] = (call, key[1], request, send)
        req_bpf = one(wires[request.packet], "pedido NG sem BPF de identidade única")
        ack_bpf = one(wires[ack.packet], "ACK NG sem BPF de identidade única")
        if len(captured_requests[key]) != 1 or len(captured_responses.get(key, ())) != 1:
            raise ValueError("troca NG sem cobertura BPF inequívoca")
        observation = {
            "operation": command.decode("ascii"),
            "ng_port": key[1],
            "origin_peer": origin.peer,
            "target_peer": target.peer,
            "origin_call_sha256": hashlib.sha256(origin.call).hexdigest(),
            "target_call_sha256": hashlib.sha256(target.call).hexdigest(),
            "cookie_sha256": hashlib.sha256(key[2]).hexdigest(),
            "pid": request.pid,
            "tid": request.tid,
            "process_ns": {"request_end": request.end, "reply_end": ack.end, "sip_start": send.start},
            "bpf_record": [req_bpf.position, ack_bpf.position, target.capture.position],
            "bpf_ns": [req_bpf.stamp, ack_bpf.stamp, target.capture.stamp],
            "bpf_reply_minus_request_ns": ack_bpf.stamp - req_bpf.stamp,
            "bpf_sip_minus_reply_ns": target.capture.stamp - ack_bpf.stamp,
        }
        if req_bpf.wall_stamp is not None:
            wall_request, wall_ack, wall_sip = req_bpf.wall_stamp, ack_bpf.wall_stamp, target.capture.wall_stamp
            observation.update(
                pcap_realtime_ns=[wall_request, wall_ack, wall_sip],
                pcap_reply_minus_request_ns=wall_ack - wall_request,
                pcap_sip_minus_reply_ns=wall_sip - wall_ack,
            )
        claims[target.capture.packet] = observation

    overlapping_send_returns = 0
    for pair in pairs.values():
        offer = pair.get(b"offer")
        answer = pair.get(b"answer")
        if (not offer or not answer or offer[:2] != answer[:2]
                or offer[3].start >= answer[2].start):
            raise ValueError("par SIP sem OFFER/ANSWER recíproco e em ordem no processo")
        # Outro worker pode receber o 200 enquanto o TID que enviou o INVITE ainda não retomou.
        overlapping_send_returns += offer[3].end >= answer[2].start
    if sip_out != Counter(claims.keys()):
        raise ValueError("cobertura de envios SIP diverge entre processo e BPF")

    transactions = list(claims.values())
    report = {"scope": "diagnostic_sip_process_order", "capacity_eligible": False,
              "codec": codec, "payload_type": profile["pt"], "dialog_pairs": len(pairs),
            "transactions": len(transactions),
            "overlapping_offer_send_returns": overlapping_send_returns,
            "bpf_inversions": {
                name: sum(row[name] < 0 for row in transactions)
                for name in ("bpf_reply_minus_request_ns", "bpf_sip_minus_reply_ns")
            },
            "bpf_ties": {
                name: sum(row[name] == 0 for row in transactions)
                for name in ("bpf_reply_minus_request_ns", "bpf_sip_minus_reply_ns")
            },
            "evidence": transactions}
    if transactions and "pcap_realtime_ns" in transactions[0]:
        wall_fields = ("pcap_reply_minus_request_ns", "pcap_sip_minus_reply_ns")
        report["pcap_inversions"] = {name: sum(row[name] < 0 for row in transactions) for name in wall_fields}
        report["pcap_ties"] = {name: sum(row[name] == 0 for row in transactions) for name in wall_fields}
    return report


def audit(directory):
    paths = {"process": directory / "bridge/sip-process-order.jsonl",
             "bpf": directory / "clock-control/monotonic.bin"}
    result_path = directory / "bridge/result.json"
    content = result_path.read_bytes() if result_path.is_file() else None
    result = json.loads(content) if content is not None else {}
    mode = result.get("mode", "bridge")
    codecs = {"bridge": "PCMA", "passthrough_g729": "G729"}
    if mode not in codecs:
        raise ValueError(f"modo sem diagnóstico de ordem SIP/NG: {mode}")
    if mode == "passthrough_g729":
        paths["pcap"] = directory / "clock-control/wall.pcap"
        paths["pcap_log"] = directory / "clock-control/tcpdump.log"
        if "0 packets dropped by kernel" not in paths["pcap_log"].read_text(encoding="ascii").splitlines():
            raise ValueError("PCAP de controle sem confirmação de zero descartes")
    hashes = {}
    for key, path in paths.items():
        with path.open("rb") as stream:
            hashes[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    if content is not None:
        diagnostic = result.get("sip_process_order", {})
        if not isinstance(diagnostic, dict) or diagnostic.get("trace_sha256") != hashes["process"]:
            raise ValueError("SHA-256 do trace diverge do resultado da rodada")
        if mode == "passthrough_g729" and diagnostic.get("capacity_eligible") is not False:
            raise ValueError("rastreio G.729 sem declaração de inelegibilidade de capacidade")
        hashes["result"] = hashlib.sha256(content).hexdigest()
    report = audit_rows(read_process(paths["process"]), read_capture(paths["bpf"], paths.get("pcap")),
                        codec=codecs[mode])
    native = directory / "native-inputs.txt"
    native_taps = [line.split()[1] for line in native.read_text(encoding="utf-8").splitlines()
                   if line.startswith("clock_control_tap ")] if native.is_file() else []
    collector_path = directory / "clock-control/collector.json"
    if native_taps or collector_path.is_file():
        raw_collector = collector_path.read_bytes()
        collector = json.loads(raw_collector)
        tap = collector.get("tap_protocol")
        if tap not in {"ETH_P_ALL", "ETH_P_IP"} or (native_taps and native_taps != [tap]):
            raise ValueError("identificação do tap diverge do manifesto nativo")
        if tap == "ETH_P_ALL":
            if mode != "passthrough_g729" or native_taps != [tap]:
                raise ValueError("tap antecipado exige o manifesto do canário nativo G.729")
            protocol_path = directory / "clock-control/protocol-report.json"
            raw_protocol = protocol_path.read_bytes()
            protocol = json.loads(raw_protocol)
            expected = {paths[key].name: hashes[key] for key in ("bpf", "pcap", "pcap_log")}
            if (protocol.get("status") != "PASS" or protocol.get("collector") != collector
                    or protocol.get("inputs_sha256") != expected):
                raise ValueError("tap antecipado sem qualificação de capturas vinculada ao coletor")
            hashes["clock_protocol"] = hashlib.sha256(raw_protocol).hexdigest()
        report["clock_collector"] = collector
        hashes["clock_collector"] = hashlib.sha256(raw_collector).hexdigest()
    return {**report, "inputs_sha256": hashes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.directory), indent=2))
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
