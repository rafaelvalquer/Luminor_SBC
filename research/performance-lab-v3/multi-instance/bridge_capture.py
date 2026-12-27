"""Valida SIP, NG e mídia PCMA da captura local P4."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from bridge_config import SBC_IP, Daemon, peers_for, set_by_trunk


@dataclass(frozen=True)
class Packet:
    time: float
    src: str
    dst: str
    sport: int
    dport: int
    data: bytes


def parse_rows(rows: str) -> list[Packet]:
    return [Packet(float(at), src, dst, int(sport), int(dport), bytes.fromhex(data.replace(":", "")))
            for at, src, dst, sport, dport, data in (line.split("\t") for line in rows.splitlines())
            if data]


def verify_capture_tail(packets: list[Packet], port: int, marker: bytes) -> float:
    stamps = [p.time for p in packets if p.src == p.dst == "127.0.0.1"
              and p.sport == p.dport == port and p.data == marker]
    if len(stamps) != 1:
        raise ValueError("captura não comprova a barreira UDP após a drenagem")
    return stamps[0]


def read_ng(data: bytes) -> tuple[bytes, dict]:
    cookie, payload = data.split(b" ", 1)
    if not cookie:
        raise ValueError("cookie NG vazio")
    if payload.startswith(b"{"):
        value = json.loads(payload)
        return cookie, {key.encode(): value.encode() if isinstance(value, str) else value
                        for key, value in value.items()}

    def parse(start: int, depth: int = 0):
        if depth > 30 or start >= len(payload):
            raise ValueError("estrutura NG inválida")
        token = payload[start:start + 1]
        if match := re.match(rb"[0-9]+:", payload[start:]):
            offset = start + match.end()
            end = offset + int(match.group()[:-1])
            if end > len(payload):
                raise ValueError("string NG incompleta")
            return payload[offset:end], end
        if token == b"i":
            end = payload.index(b"e", start)
            return int(payload[start + 1:end]), end + 1
        if token not in (b"d", b"l"):
            raise ValueError("tipo NG inválido")
        values = []
        offset = start + 1
        while payload[offset:offset + 1] != b"e":
            value, offset = parse(offset, depth + 1)
            values.append(value)
        if token == b"d":
            if len(values) % 2 or any(not isinstance(k, bytes) for k in values[::2]):
                raise ValueError("dicionário NG inválido")
            result = dict(zip(values[::2], values[1::2]))
            if len(result) != len(values) // 2:
                raise ValueError("campo NG duplicado")
            return result, offset + 1
        return values, offset + 1

    value, end = parse(0)
    if not cookie or end != len(payload) or not isinstance(value, dict):
        raise ValueError("datagrama NG inválido")
    return cookie, value


def media_address(data: bytes, *, payload_type=8, rtpmap=None, telephone_event=False) -> tuple[str, int]:
    # SDP fixture has one audio section and one connection per scope.
    _, separator, body = data.partition(b"\r\n\r\n")
    lines = (body if separator else data).splitlines()
    media = None
    pt = str(payload_type).encode("ascii")
    payloads = pt + (b" 101" if telephone_event else b"")
    mappings = []
    event_mappings, event_ranges = [], []
    connections = [[], []]
    for line in lines:
        if line.startswith(b"m="):
            match = re.fullmatch(rb"m=audio ([0-9]+) RTP/AVP " + payloads, line)
            if media is not None or not match:
                raise ValueError(f"SDP precisa anunciar uma seção de áudio com PT {payload_type}")
            media = int(match[1])
        if line.startswith(b"c="):
            match = re.fullmatch(rb"c=IN IP4 ([0-9.]+)", line)
            if not match:
                raise ValueError("conexão SDP IPv4 inválida")
            connections[media is not None].append(match[1].decode("ascii"))
        if rtpmap is not None and (mapping := re.fullmatch(rb"a=rtpmap:" + pt + rb"(?:[ \t]+(.*))?", line, re.I)):
            mappings.append((mapping[1] or b"").strip().lower().removesuffix(b"/1"))
        if telephone_event:
            if mapping := re.fullmatch(rb"a=rtpmap:101(?:[ \t]+(.*))?", line, re.I):
                if media is None:
                    raise ValueError("telephone-event anunciado fora da seção de áudio")
                event_mappings.append((mapping[1] or b"").strip().lower().removesuffix(b"/1"))
            if event_range := re.fullmatch(rb"a=fmtp:101(?:[ \t]+(.*))?", line, re.I):
                if media is None:
                    raise ValueError("telephone-event anunciado fora da seção de áudio")
                event_ranges.append((event_range[1] or b"").strip())
    if mappings and mappings != [rtpmap.lower().encode("ascii")]:
        raise ValueError(f"SDP redefiniu ou duplicou o mapeamento do PT {payload_type}")
    if telephone_event and (event_mappings != [b"telephone-event/8000"] or event_ranges != [b"0-15"]):
        raise ValueError("SDP sem telephone-event PT 101, clock 8000 e faixa 0-15 inequívocos")
    session, audio = connections
    if media is None or not 0 < media < 65535 or len(session) > 1 or len(audio) > 1:
        raise ValueError("SDP sem porta válida ou com conexão ambígua")
    return one(set(audio or session), "endereço de conexão SDP"), media


def sip_values(payload: bytes, field: bytes) -> list[bytes]:
    headers = payload.split(b"\r\n\r\n", 1)[0]
    return [value.strip() for value in re.findall(
        rb"(?im)^(?:" + field + rb"):[ \t]*(.+)$", headers)]


def sip_ids(packets: list[Packet]) -> set[bytes]:
    return {call_id for p in packets for call_id in sip_values(p.data, rb"Call-ID|i")}


def matches_control(payload: bytes, call_id: bytes, status: int) -> bool:
    return (payload.startswith(f"SIP/2.0 {status} ".encode())
            and sip_values(payload, rb"Call-ID|i") == [call_id]
            and sip_values(payload, b"CSeq") == [b"1 INVITE"])


def verify_controls(packets: list[Packet], controls: tuple, ng_ports=(22230, 22231)) -> None:
    first_valid = min((p.time for p in packets if p.dst == SBC_IP
                       and p.data.startswith(b"INVITE ")
                       and not any(probe.call_id in sip_ids([p]) for probe in controls)),
                      default=None)
    if first_valid is None:
        raise ValueError("captura sem INVITE válido após controles")
    for probe in controls:
        requests = [p for p in packets if p.src == probe.caller and p.dst == SBC_IP
                    and p.sport == p.dport == 5060 and p.data.startswith(b"INVITE ")
                    and sip_ids([p]) == {probe.call_id} and sip_values(p.data, b"CSeq") == [b"1 INVITE"]]
        if not requests:
            raise ValueError("controle SIP sem INVITE identificado")
        expected_uri = f"INVITE sip:{probe.number}@{SBC_IP}:5060 SIP/2.0".encode()
        if any(p.data.splitlines()[0] != expected_uri for p in requests):
            raise ValueError("controle SIP com R-URI diferente do esperado")
        start = min(p.time for p in requests)
        finals = []
        for p in packets:
            if (p.time >= start and p.src == SBC_IP and p.dst == probe.caller and p.sport == p.dport == 5060
                    and probe.call_id in sip_ids([p]) and b"1 INVITE" in sip_values(p.data, b"CSeq")
                    and re.match(rb"SIP/2\.0 [2-6][0-9]{2}(?: |\r)", p.data)):
                finals.append(p)
        if not finals or min(p.time for p in finals) >= first_valid:
            raise ValueError("controle SIP sem recusa correlacionada")
        if any(not matches_control(p.data, probe.call_id, probe.status) for p in finals):
            raise ValueError("controle SIP com resposta final contraditória")
        if any(start <= p.time < first_valid and p.src == SBC_IP and p.data.startswith(b"INVITE ")
               for p in packets):
            raise ValueError("controle SIP originou INVITE de egresso")
        if any(p.src == SBC_IP and p.data.startswith(b"INVITE ") and probe.call_id in sip_ids([p])
               for p in packets):
            raise ValueError("controle SIP vazou Call-ID para egresso")
        if any(start <= p.time < first_valid and p.src == p.dst == "127.0.0.1"
               and p.dport in ng_ports
               and read_ng(p.data)[1].get(b"command") in {b"offer", b"answer", b"delete"}
               for p in packets):
            raise ValueError("controle SIP gerou operação NG de sessão")

def one(values: set, label: str):
    if len(values) != 1:
        raise ValueError(f"{label}: esperada uma identidade, observadas {len(values)}")
    return next(iter(values))


def rtp(data: bytes) -> bool:
    return len(data) >= 2 and data[0] >> 6 == 2 and not 192 <= data[1] <= 223


def verify_trace(packets: list[Packet], layout: tuple[Daemon, ...],
                 overlap: dict[int, list[str]], survivor: dict[int, list[str]],
                 *, dialogs: int | None = None) -> list[dict]:
    known_ports = {daemon.ng_port for daemon in layout}
    replies = {}
    requests = {}
    for packet in packets:
        if packet.src != "127.0.0.1" or packet.dst != "127.0.0.1":
            continue
        if packet.sport in known_ports:
            cookie, msg = read_ng(packet.data)
            replies.setdefault((packet.sport, packet.dport, cookie), []).append((packet, msg))
        if packet.dport in known_ports:
            cookie, msg = read_ng(packet.data)
            if msg.get(b"command") in (b"offer", b"answer", b"delete"):
                requests.setdefault((packet.dport, packet.sport, cookie), []).append((packet, msg))

    by_call = {}
    for key, instances in requests.items():
        packet, msg = instances[0]
        if any(other != msg for _, other in instances):
            raise ValueError("cookie NG reutilizado com corpo diferente")
        ack = [(reply, response) for reply, response in replies.get(key, [])
               if reply.time >= packet.time]
        if not ack:
            raise ValueError("operação NG sem confirmação ok")
        if any(response.get(b"result") != b"ok" or response != ack[0][1]
               for _, response in ack):
            raise ValueError("resposta NG com erro ou replay inconsistente")
        call_id = msg.get(b"call-id")
        if not isinstance(call_id, bytes) or not call_id:
            raise ValueError("operação NG sem Call-ID")
        confirmed, response = min(ack, key=lambda pair: pair[0].time)
        by_call.setdefault(call_id.decode("utf-8"), []).append((packet, msg, response, confirmed.time))

    peers = peers_for(layout, dialogs)
    if len(by_call) != len(peers):
        raise ValueError(f"são esperados {len(peers)} Call-IDs NG distintos")
    if overlap.keys() != known_ports or survivor.keys() != known_ports:
        raise ValueError("snapshot NG omitiu ou acrescentou um daemon")
    evidence = []
    used_calls = set()
    daemons_by_set = {daemon.set_id: daemon for daemon in layout}
    trunk_sets = set_by_trunk(layout, dialogs)
    for index, (uac, uas, _) in enumerate(peers):
        daemon = daemons_by_set[trunk_sets[f"pbx_{index}"]]
        to_uac = [p for p in packets if p.src == SBC_IP and p.dst == uac and p.sport == 5060
                  and p.dport == 5060 and p.data.startswith(b"SIP/2.0 200")
                  and re.search(rb"(?im)^CSeq:[ \t]*1[ \t]+INVITE\s*$", p.data)]
        to_uas = [p for p in packets if p.src == SBC_IP and p.dst == uas and p.sport == 5060
                  and p.dport == 5060 and p.data.startswith(b"INVITE ")]
        uac_id = one(sip_ids(to_uac), "Call-ID da perna UAC")
        uas_id = one(sip_ids(to_uas), "Call-ID da perna UAS")
        if uac_id == uas_id:
            raise ValueError("esperadas pernas SIP distintas do B2BUA")
        for source, target, call_leg in ((uac, SBC_IP, uac_id), (SBC_IP, uas, uas_id)):
            for method in (b"ACK ", b"BYE "):
                request = [p for p in packets if p.src == source and p.dst == target
                           and p.sport == p.dport == 5060 and p.data.startswith(method)]
                if call_leg not in sip_ids(request):
                    raise ValueError("falta ACK ou BYE em uma perna SIP")
            bye_ok = [p for p in packets if p.src == target and p.dst == source
                      and p.sport == p.dport == 5060 and p.data.startswith(b"SIP/2.0 200")
                      and re.search(rb"(?im)^CSeq:[ \t]*[0-9]+[ \t]+BYE\s*$", p.data)]
            if call_leg not in sip_ids(bye_ok):
                raise ValueError("falta confirmação SIP do BYE")
        answer_address = one({media_address(p.data) for p in to_uac}, "RTP no SDP da resposta")
        offer_address = one({media_address(p.data) for p in to_uas}, "RTP no SDP da oferta")
        answer_port, offer_port = answer_address[1], offer_address[1]
        if (not all(address == SBC_IP and port % 2 == 0 and daemon.port_min <= port <= daemon.port_max
                    for address, port in (answer_address, offer_address)) or answer_port == offer_port):
            raise ValueError("endereço ou porta do SDP Bridge fora da faixa alocada ao set")
        from_uac = [p for p in packets if p.src == uac and p.dst == SBC_IP and p.sport == p.dport == 5060
                    and p.data.startswith(b"INVITE ") and uac_id in sip_ids([p])]
        from_uas = [p for p in packets if p.src == uas and p.dst == SBC_IP and p.sport == p.dport == 5060
                    and p.data.startswith(b"SIP/2.0 200") and uas_id in sip_ids([p])
                    and re.search(rb"(?im)^CSeq:[ \t]*[0-9]+[ \t]+INVITE\s*$", p.data)]
        uac_media = one({media_address(p.data) for p in from_uac}, "mídia original UAC")
        uas_media = one({media_address(p.data) for p in from_uas}, "mídia original UAS")
        if uac_media[0] != uac or uas_media[0] != uas:
            raise ValueError("endereço do SDP original diverge do peer SIP local")
        candidates = set()
        for call_id, events in by_call.items():
            offers = {media_address(r.get(b"sdp", b"")) for _, q, r, _ in events if q[b"command"] == b"offer"}
            answers = {media_address(r.get(b"sdp", b"")) for _, q, r, _ in events if q[b"command"] == b"answer"}
            if offers == {offer_address} and answers == {answer_address}:
                candidates.add(call_id)
        call_id = one(candidates, "identidade NG associada à oferta e resposta SIP")
        events = by_call[call_id]
        if call_id in used_calls or {p.dport for p, _, _, _ in events} != {daemon.ng_port}:
            raise ValueError("chamada NG mudou de daemon ou está compartilhada")
        used_calls.add(call_id)
        ordered = sorted(events, key=lambda item: item[0].time)
        if [request[b"command"] for _, request, _, _ in ordered] != [b"offer", b"answer", b"delete"]:
            raise ValueError("lifecycle NG repetido, fora de ordem ou incompleto")
        offer, answer, delete = ordered
        if not (offer[0].time <= offer[3] < answer[0].time <= answer[3] < delete[0].time <= delete[3]):
            raise ValueError("confirmações NG fora da ordem do ciclo")
        answer_ready = answer[3]
        delete_at = delete[0].time
        if call_id not in overlap[daemon.ng_port] or any(
                call_id in calls for port, calls in overlap.items() if port != daemon.ng_port):
            raise ValueError("snapshot NG durante sobreposição diverge da captura")
        expected_survivor = index > 0
        if (call_id in survivor[daemon.ng_port]) != expected_survivor or any(
                call_id in calls for port, calls in survivor.items() if port != daemon.ng_port):
            raise ValueError("snapshot NG após primeiro delete diverge da captura")

        evidence.append({"set": daemon.set_id, "ng_port": daemon.ng_port, "ng_call_id": call_id,
                         "sip_uac_id": uac_id.decode("utf-8"), "sip_uas_id": uas_id.decode("utf-8"),
                         "offer_port": offer_port, "answer_port": answer_port,
                         "answer_at": answer_ready, "delete_at": delete_at,
                         "delete_confirmed_at": delete[3],
                         "legs": ((uac_media, answer_address, offer_address, uas_media),
                                  (uas_media, offer_address, answer_address, uac_media))})

    if sum(map(len, overlap.values())) != len(peers) or sum(map(len, survivor.values())) != len(peers) - 1:
        raise ValueError("snapshot NG contém identidades excedentes ou duplicadas")
    relay_ports = [call[key] for call in evidence for key in ("offer_port", "answer_port")]
    if len(relay_ports) != len(set(relay_ports)):
        raise ValueError("chamadas concomitantes reutilizaram porta RTP no SBC")
    windows = verify_media(packets, evidence)
    for call, directions in zip(evidence, windows):
        del call["legs"]
        call["rtp"] = directions
    return evidence


def verify_media(packets: list[Packet], calls: list[dict]) -> list[list[dict]]:
    streams = {leg: {} for call in calls for leg in call["legs"]}
    incoming_flows = {(leg[0], leg[1]): leg for leg in streams}
    outgoing_flows = {(leg[2], leg[3]): leg for leg in streams}
    endpoints = {leg[0][0] for leg in streams}
    incoming = {leg: {} for leg in streams}
    ingress_sequences = {leg: set() for leg in streams}
    egress_sequences = {leg: set() for leg in streams}
    eligible_egress = {leg: set() for leg in streams}
    cutoffs = {leg: (call["answer_at"], call["delete_at"]) for call in calls for leg in call["legs"]}
    confirmed_deletes = {leg: call["delete_confirmed_at"] for call in calls for leg in call["legs"]}
    for packet in sorted(packets, key=lambda packet: packet.time):
        if packet.src in endpoints and packet.dst in endpoints:
            raise ValueError("UDP direto entre peers da prova")
        if not rtp(packet.data):
            continue
        if not ((packet.src == SBC_IP and packet.dst in endpoints)
                or (packet.dst == SBC_IP and packet.src in endpoints)):
            continue
        if packet.data[0] != 128 or packet.data[1] & 127 != 8 or len(packet.data) != 172:
            raise ValueError("RTP PCMA precisa trazer 160 bytes a cada 20 ms")
        flow = ((packet.src, packet.sport), (packet.dst, packet.dport))
        identity = (packet.data[8:12], packet.data[2:4])
        if packet.src in endpoints and packet.dst == SBC_IP:
            leg = incoming_flows.get(flow)
            if leg is None:
                raise ValueError("RTP de ingresso fora da tupla SDP")
            if cutoffs[leg][0] <= packet.time < cutoffs[leg][1]:
                if identity in ingress_sequences[leg]:
                    raise ValueError("RTP duplicado no ingresso")
                ingress_sequences[leg].add(identity)
                incoming[leg][packet.data] = packet.time
        if packet.src == SBC_IP and packet.dst in endpoints:
            leg = outgoing_flows.get(flow)
            if leg is None:
                raise ValueError("RTP de egresso cruzado ou fora da tupla SDP")
            if packet.time >= confirmed_deletes[leg]:
                raise ValueError("RTP de egresso após DELETE NG confirmado")
            if packet.time >= cutoffs[leg][0]:
                if identity in egress_sequences[leg]:
                    raise ValueError("RTP duplicado no egresso")
                egress_sequences[leg].add(identity)
                eligible_egress[leg].add(packet.data)
            if packet.data in incoming[leg]:
                streams[leg].setdefault(packet.data, packet.time)

    overlap_start = max(call["answer_at"] for call in calls)
    first_delete = calls[0]["delete_at"]
    first_confirmed = calls[0]["delete_confirmed_at"]
    if not overlap_start < first_delete or any(call["delete_at"] <= first_confirmed for call in calls[1:]):
        raise ValueError("ordem de DELETE incompatível com os diálogos sobreviventes")
    shared = [[at for at in stream.values() if overlap_start <= at < first_delete]
              for stream in streams.values()]
    if any(not times for times in shared):
        raise ValueError("não houve RTP PCMA bidirecional simultâneo")
    active_start = max(min(times) for times in shared)
    active_end = min(max(times) for times in shared)
    if active_start >= active_end:
        raise ValueError("intervalos RTP não se sobrepõem")
    result = []
    for index, call in enumerate(calls):
        directions = []
        for leg in call["legs"]:
            if streams[leg].keys() != incoming[leg].keys() or streams[leg].keys() != eligible_egress[leg]:
                raise ValueError("RTP de ingresso e egresso não pareado integralmente")
            check_cadence(incoming[leg], cutoffs[leg])
            check_cadence(streams[leg], cutoffs[leg])
            times = streams[leg].values()
            simultaneous = sum(active_start <= at <= active_end for at in times)
            surviving = sum(first_confirmed < incoming[leg][packet] <= at < call["delete_at"]
                            for packet, at in streams[leg].items())
            if simultaneous < 10 or (index > 0 and surviving < 10):
                raise ValueError("RTP PCMA pareado insuficiente durante a janela esperada")
            directions.append({"source": leg[0], "target": leg[3], "matched": len(times),
                               "simultaneous": simultaneous, "after_first_delete": surviving,
                               "eligible_ingress": len(incoming[leg]),
                               "eligible_egress": len(eligible_egress[leg])})
        result.append(directions)
    return result





def check_cadence(stream: dict[bytes, float], window: tuple[float, float]) -> None:
    # PCMA a 8000 Hz: 160 amostras por pacote representam 20 ms.
    # Tolera atraso de partida/encerramento e jitter pontual da bancada.
    ordered = sorted(stream.items(), key=lambda item: item[1])
    if not ordered:
        raise ValueError("fluxo RTP vazio")
    first_at, last_at = ordered[0][1], ordered[-1][1]
    if first_at - window[0] > 0.5 or window[1] - last_at > 0.3:
        raise ValueError("cadência RTP não cobre a janela da chamada")
    expected_duration = (len(ordered) - 1) * 0.02
    if abs((last_at - first_at) - expected_duration) > max(0.08, expected_duration * 0.10):
        raise ValueError("cadência RTP incompatível com PCMA/20 ms")
    for (prev, at), (current, next_at) in zip(ordered, ordered[1:]):
        if (prev[8:12] != current[8:12]
                or (int.from_bytes(current[2:4]) - int.from_bytes(prev[2:4])) % 65536 != 1
                or (int.from_bytes(current[4:8]) - int.from_bytes(prev[4:8])) % (1 << 32) != 160):
            raise ValueError("sequência ou timestamp RTP descontínuo")
        if next_at - at > 0.08:
            raise ValueError("lacuna na cadência RTP acima de 80 ms")
