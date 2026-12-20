"""Correlacione INVITEs e NG em uma captura Ethernet local do SBC."""

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import runpy
import struct

from hold_rtp import ENDPOINTS, packets


LOOPBACK = b"\x7f\x00\x00\x01"
INGRESS = ENDPOINTS[10], ENDPOINTS[20]
EGRESS = ENDPOINTS[20], ENDPOINTS[30]
LOCAL = LOOPBACK, LOOPBACK
SIP_PORTS = range(5060, 5068)
NG_PORT = 2223
LOCAL_NG_PORTS = (NG_PORT, 22230, 22231)


@dataclass
class Observation:
    stamp: tuple[int, int]
    payload: bytes
    ambiguous: bool = False


def record(rows, key, when, payload):
    existing = rows.setdefault(key, Observation(when, payload))
    if existing.payload != payload:
        existing.ambiguous = True
    else:
        existing.stamp = min(existing.stamp, when)


def udp_payload(data):
    if len(data) < 20 or data[0] >> 4 != 4 or data[9] != 17:
        return None
    pair = data[12:16], data[16:20]
    if pair not in (INGRESS, EGRESS, LOCAL):
        return None
    offset = (data[0] & 15) * 4
    if offset < 20 or len(data) < offset + 8 or int.from_bytes(data[6:8], "big") & 0x3fff:
        raise ValueError("IPv4/UDP inválido ou fragmentado na topologia do ensaio")
    source, target, size = struct.unpack_from("!HHH", data, offset)
    end = int.from_bytes(data[2:4], "big")
    if size < 8 or end != offset + size or end > len(data):
        raise ValueError("Comprimento UDP inválido")
    return pair, source, target, data[offset + 8:end]


def sdp_port(sdp, host):
    lines = sdp.splitlines()
    addresses = {line.split()[-1] for line in lines if line.startswith(b"c=IN IP4 ")}
    media = [line for line in lines if line.startswith(b"m=")]
    if addresses != {host} or len(media) != 1:
        raise ValueError("Endereço ou mídia SDP não corresponde ao Bridge")
    match = re.fullmatch(rb"m=audio ([0-9]+) RTP/AVP [0-9]+(?: +[0-9]+)*", media[0])
    if not match or not 0 < int(match[1]) < 65536:
        raise ValueError("Porta RTP SDP inválida")
    return int(match[1])


def invite(payload, host):
    if not payload.startswith(b"INVITE "):
        return None
    headers, separator, body = payload.partition(b"\r\n\r\n")
    if not separator:
        headers, separator, body = payload.partition(b"\n\n")
    fields = {}
    aliases = {b"i": b"call-id", b"t": b"to"}
    for name, _, value in (line.partition(b":") for line in headers.splitlines()[1:]):
        name = aliases.get(name.lower(), name.lower())
        if name in (b"call-id", b"to", b"cseq"):
            if name in fields:
                raise ValueError("Cabeçalho SIP ambíguo no INVITE")
            fields[name] = value.strip()
    if not fields.get(b"to") or not fields.get(b"call-id") or not re.fullmatch(
        rb"[0-9]+[ \t]+INVITE", fields.get(b"cseq", b"")
    ):
        raise ValueError("Identidade ou CSeq ausente no INVITE")
    if re.search(rb";\s*tag\s*=", fields[b"to"], flags=re.I):
        return None
    return fields[b"call-id"], sdp_port(body, host)


def collect(stream, ng_port):
    ingress, egress, requests, replies = {}, {}, {}, {}
    for frame, (time_ns, data) in enumerate(packets(stream, ethernet=True)):
        when = (time_ns, frame)
        parsed = udp_payload(data)
        if parsed is None:
            continue
        pair, source, target, payload = parsed
        if pair == LOCAL:
            if (source == ng_port) == (target == ng_port):
                continue
            cookie, separator, body = payload.partition(b" ")
            if not cookie or not separator or not body:
                raise ValueError("Cookie NG ausente")
            if target == ng_port:
                record(requests, (source, cookie), when, body)
            else:
                record(replies, (target, cookie), when, body)
        elif source in SIP_PORTS and target in SIP_PORTS:
            incoming = pair == INGRESS
            identity = invite(payload, b"192.168.56.10" if incoming else b"192.168.56.20")
            if identity is not None:
                record(ingress if incoming else egress, identity, when, payload)
    return ingress, egress, requests, replies


def by_port(invites, calls):
    result = {}
    if len(invites) != calls or len({call_id for call_id, _ in invites}) != calls:
        raise ValueError(f"Quantidade ou identidade dos INVITEs divergiu de {calls} chamadas")
    for (_, port), seen in invites.items():
        if port in result or seen.ambiguous:
            raise ValueError("Porta RTP ou retransmissão SIP ambígua")
        result[port] = seen.stamp
    return result


def percentiles(values):
    ordered = sorted(values)
    return {f"p{p}": ordered[(len(ordered) * p + 99) // 100 - 1] / 1_000_000
            for p in (50, 95, 99)}


def analyze(stream, calls, *, ng_port=NG_PORT, include_ingress_order=False):
    if calls <= 0:
        raise ValueError("A quantidade de chamadas deve ser positiva")
    if ng_port not in LOCAL_NG_PORTS:
        raise ValueError("Porta NG sem perfil local reconhecido")
    decode = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                               "check-p7-media-call-correlation.py"))["decode"]
    sip_in, sip_out, requests, replies = collect(stream, ng_port)
    incoming, outgoing = by_port(sip_in, calls), by_port(sip_out, calls)
    segments = {name: [] for name in
                ("ingress_to_offer", "offer_to_ng_response", "ng_response_to_egress", "ingress_to_egress")}
    ordered = [] if include_ingress_order else None
    for key, offer in requests.items():
        if offer.ambiguous:
            raise ValueError("Cookie e porta cliente NG cobrem requisições diferentes")
        request = decode(offer.payload)
        if request.get("command") != "offer":
            continue
        answer = replies.get(key)
        if answer is None or answer.ambiguous:
            raise ValueError("Resposta NG ausente ou transação ambígua")
        response = decode(answer.payload)
        if response.get("result") != "ok" or not isinstance(response.get("sdp"), str):
            raise ValueError("Resposta da oferta NG sem SDP confirmado")
        if not isinstance(request.get("sdp"), str):
            raise ValueError("Oferta NG sem SDP")
        source = sdp_port(request["sdp"].encode(), b"192.168.56.10")
        relay = sdp_port(response["sdp"].encode(), b"192.168.56.20")
        if source not in incoming or relay not in outgoing:
            raise ValueError("Porta NG sem correspondência SIP única")
        start, end = incoming.pop(source), outgoing.pop(relay)
        if not start < offer.stamp < answer.stamp < end:
            raise ValueError("Cronologia SIP e NG inválida")
        start_ns, offer_ns, answer_ns, end_ns = start[0], offer.stamp[0], answer.stamp[0], end[0]
        durations = (offer_ns - start_ns, answer_ns - offer_ns, end_ns - answer_ns, end_ns - start_ns)
        for observations, duration in zip(segments.values(), durations, strict=True):
            observations.append(duration)
        if ordered is not None:
            ordered.append((start, durations))
    if incoming or outgoing or len(segments["ingress_to_egress"]) != calls:
        raise ValueError("Cobertura da sinalização SIP/NG não confirmou todas as chamadas")
    report = {"calls": calls, "latency_ms": {name: percentiles(values) for name, values in segments.items()}}
    if ordered is not None:
        ordered.sort(key=lambda entry: entry[0])
        first_ns = ordered[0][0][0]
        report["ingress_order"] = [
            {"ordinal": ordinal, "ingress_offset_ns": stamp[0] - first_ns,
             "durations_ns": dict(zip(segments, durations, strict=True))}
            for ordinal, (stamp, durations) in enumerate(ordered, 1)
        ]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--ng-port", type=int, choices=LOCAL_NG_PORTS, default=NG_PORT)
    parser.add_argument("--include-ingress-order", action="store_true",
                        help="inclua durações por ordem de ingresso, sem identificadores SIP")
    args = parser.parse_args()
    try:
        with args.capture.open("rb") as stream:
            report = analyze(stream, args.calls, ng_port=args.ng_port,
                             include_ingress_order=args.include_ingress_order)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Falha ao correlacionar SIP/NG: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
