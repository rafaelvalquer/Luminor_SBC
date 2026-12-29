"""Audita o ciclo offer, answer e delete observado na carga P4."""
from collections import Counter, defaultdict
from functools import partial
from pathlib import Path
import sys

from bridge_capture import media_address, read_ng
from bridge_config import SBC_IP
from rtp_analysis import _ipv4_udp, _iter_pcap

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opensips"))
from audit_sip_ng_teardown import leg, parse_sip

TAIL_PORT = 31999
COMMANDS = (b"offer", b"answer", b"delete")


def audit(path: Path, layout, shards, expected_by_shard: list[int], marker: bytes,
          *, expected_packets: int, payload_type=8, rtpmap=None,
          peer_payload_type=None, peer_rtpmap=None) -> dict:
    return audit_records(_iter_pcap(path, strict_records=True), layout, shards, expected_by_shard, marker,
                         expected_packets=expected_packets, payload_type=payload_type, rtpmap=rtpmap,
                         peer_payload_type=peer_payload_type, peer_rtpmap=peer_rtpmap)


def audit_records(records, layout, shards, expected_by_shard: list[int], marker: bytes,
                  *, expected_packets: int, payload_type=8, rtpmap=None, marker_port=TAIL_PORT,
                  marker_source_port=TAIL_PORT, include_bye_frames=False,
                  peer_payload_type=None, peer_rtpmap=None) -> dict:
    transcoding = peer_payload_type is not None
    if ((peer_payload_type is None) != (peer_rtpmap is None)
            or (transcoding and peer_payload_type == payload_type)):
        raise ValueError("codec da perna de destino exige PT distinto e rtpmap")
    if transcoding and payload_type == 8 and rtpmap is None:
        rtpmap = "PCMA/8000"
    daemons = {daemon.ng_port: daemon for daemon in layout.daemons}
    media = partial(media_address, payload_type=payload_type, rtpmap=rtpmap)
    peer_media = (partial(media_address, payload_type=peer_payload_type, rtpmap=peer_rtpmap)
                  if transcoding else media)
    sip_media = media if payload_type != 8 or rtpmap is not None else None
    callers = {shard.uac_ip: shard for shard in shards}
    requests, responses = {}, {}
    sip = defaultdict(list)
    tail = []
    frame = 0
    for frame, (at, raw, kind) in enumerate(records, 1):
        packet = _ipv4_udp(raw, kind)
        if not packet:
            raise ValueError("captura P4 contém datagrama inválido")
        src, dst, sport, dport, data, _ = packet
        if sport == dport == 5060:
            # Destino: INVITE originado pelo SBC e resposta recebida pelo SBC.
            parser = sip_media
            if transcoding:
                response = data.startswith(b"SIP/2.0 ")
                if (dst if response else src) == SBC_IP:
                    parser = peer_media
            if message := parse_sip(frame, at, packet, sdp_parser=parser):
                sip[message.call].append(message)
            continue
        if src != "127.0.0.1" or dst != "127.0.0.1":
            continue
        if dport == marker_port and (marker_source_port is None or sport == marker_source_port) and data == marker:
            tail.append(at)
        if dport in daemons and sport in daemons:
            raise ValueError("direção NG ambígua")
        if dport in daemons:
            cookie, message = read_ng(data)
            if message.get(b"command") not in COMMANDS:
                continue
            key = (dport, sport, cookie)
            initial = requests.setdefault(key, (at, message))
            if message != initial[1]:
                raise ValueError("cookie NG reutilizado com conteúdo divergente")
        elif sport in daemons:
            cookie, message = read_ng(data)
            key = (sport, dport, cookie)
            if key not in requests:
                continue
            initial = responses.setdefault(key, (at, message))
            if message != initial[1] or message.get(b"result") != b"ok":
                raise ValueError("resposta NG com erro ou retransmissão divergente")
    if frame != expected_packets:
        raise ValueError(f"captura P4 contém {frame} dos {expected_packets} registros informados")
    if len(tail) != 1:
        raise ValueError("captura P4 sem marcador final único")
    sessions = defaultdict(list)
    for key, (when, request) in requests.items():
        call = request.get(b"call-id")
        if not isinstance(call, bytes) or not call:
            raise ValueError("operação NG sem Call-ID")
        if key not in responses:
            raise ValueError("operação NG sem resposta confirmada no mesmo socket")
        ack, response = responses[key]
        if not when <= ack < tail[0]:
            raise ValueError("operação NG fora da janela de captura")
        sessions[call].append((when, ack, key[0], request, response))

    inbound = defaultdict(list)
    outbound = defaultdict(list)
    for messages in sip.values():
        dialogue = leg(messages)
        if dialogue is None or dialogue[3] is None:
            continue
        invite, answer, _, _ = dialogue
        src, dst = (endpoint[0] for endpoint in invite.path)
        if dst == SBC_IP:
            inbound[src, invite.sdp, answer.sdp].append(dialogue)
        elif src == SBC_IP:
            outbound[dst, invite.sdp, answer.sdp].append(dialogue)

    per_shard, per_port = Counter(), Counter()
    joint = [Counter() for _ in shards]
    used_sip_calls = set()
    media_sessions = []
    for events in sessions.values():
        events.sort(key=lambda event: event[0])
        if (tuple(request[b"command"] for _, _, _, request, _ in events) != COMMANDS
                or len({event[2] for event in events}) != 1):
            raise ValueError("ciclo NG incompleto, repetido ou com mudança de daemon")
        offer, answer, delete = events
        if not (offer[1] <= answer[0] and answer[1] <= delete[0]):
            raise ValueError("confirmações NG fora de ordem")
        caller_media = media(offer[3][b"sdp"])
        callee_media = peer_media(answer[3][b"sdp"])
        offer_media = peer_media(offer[4][b"sdp"])
        answer_media = media(answer[4][b"sdp"])
        shard = callers.get(caller_media[0])
        if shard is None or callee_media[0] != shard.uas_ip:
            raise ValueError("SDP de oferta e resposta não pertence ao mesmo shard")
        port = offer[2]
        daemon = daemons[port]
        if daemon.set_id != layout.trunk_sets[f"pbx_{shard.index}"]:
            raise ValueError("oferta NG encaminhada para o set incorreto")
        # A transcodificação distingue os papéis pelo codec mesmo se a tupla for compartilhada.
        if (not transcoding and offer_media == answer_media) or any(
                address != SBC_IP or media_port % 2 or not daemon.port_min <= media_port <= daemon.port_max
                for address, media_port in (offer_media, answer_media)):
            raise ValueError("SDP NG anunciou portas fora da reserva do daemon")
        left = [dialogue for dialogue in inbound[shard.uac_ip, caller_media, answer_media]
                if dialogue[0].time <= offer[0] and answer[1] <= dialogue[1].time <= delete[0]]
        right = [dialogue for dialogue in outbound[shard.uas_ip, offer_media, callee_media]
                 if offer[1] <= dialogue[0].time <= dialogue[1].time <= answer[0]]
        if len(left) != 1 or len(right) != 1:
            raise ValueError("ciclo NG sem duas pernas SIP completas e correlacionadas")
        left, right = left[0], right[0]
        legs = {left[0].call, right[0].call}
        if (len(legs) != 2 or legs & used_sip_calls
                or right[0].linked_call != left[0].call or left[1].linked_call != right[0].call
                or not left[2].time <= delete[0] or max(left[3].time, right[3].time) >= tail[0]):
            raise ValueError("vínculo SIP, BYE/200 ou encerramento NG divergente")
        used_sip_calls.update(legs)
        media_sessions.append({
            "ng_port": port, "caller": caller_media, "callee": callee_media,
            "offer": offer_media, "answer": answer_media, "offered": offer[0],
            "answered": answer[0], "deleted": delete[1],
            "first_bye": min(left[2].time, right[2].time), "delete_request": delete[0],
            "closed": max(delete[1], left[3].time, right[3].time) + 0.25,
        })
        if include_bye_frames:
            media_sessions[-1]["bye_frames"] = (left[2].frame, right[2].frame)
            media_sessions[-1]["bye_reply_frames"] = (left[3].frame, right[3].frame)
        per_shard[shard.index] += 1
        per_port[port] += 1
        joint[shard.index][port] += 1
    observed = [per_shard[index] for index in range(len(shards))]
    if observed != expected_by_shard:
        raise ValueError(f"ciclos NG por shard {observed} divergem de {expected_by_shard}")
    if layout.native and any(len(ports) < 2 for ports in joint):
        raise ValueError("controle nativo sem seleção de mais de um socket em cada shard")
    return {"complete": True, "calls_by_shard": observed, "calls_by_port": dict(per_port),
            "calls_by_shard_and_port": [dict(sorted(ports.items())) for ports in joint],
            "confirmed_operations": len(requests), "sip_legs_with_bye_200": len(used_sip_calls),
            "capture_tail_at": tail[0], "media_sessions": media_sessions}
