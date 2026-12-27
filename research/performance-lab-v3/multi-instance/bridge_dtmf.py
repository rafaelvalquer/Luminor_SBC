"""Canário PCMA e RFC 4733 bidirecional em dois sets P4."""

from contextlib import ExitStack
from dataclasses import dataclass
import runpy
import select
import struct
import sys
import time

from bridge_capture import media_address, sip_values
from bridge_config import SBC_IP, peers_for
from bridge_lifecycle import LAB, added_session, query_generation, remove_confirmed, snapshot
from bridge_lifecycle_wire import confirm, finals, ng_operations, parse_sip, relay, require, step


DIGITS = ((5, 9), (3, 7))
EVENT_PT = 101
DURATIONS = (160, 320, 480, 640, 800, 800, 800)
HEADER = struct.Struct("!BBHII")


def offer(leg):
    body = leg.sdp("sendrecv")
    return body.replace("RTP/AVP 8\r\n", "RTP/AVP 8 101\r\n").replace(
        "a=sendrecv\r\n", "a=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-15\r\na=sendrecv\r\n")


def establish(call, sip):
    caller, callee = call.legs
    seq, _ = caller.send_request("INVITE", body=offer(caller))
    incoming = sip["forwarded_invite"](caller, callee)
    callee.call_id = incoming.fields["call-id"]
    callee.origin = f"{incoming.fields['to']};tag={callee.local_tag}"
    callee.destination = incoming.fields["from"]
    callee.uri = sip["contact"](incoming.fields)
    callee.route = incoming.fields.get("record-route")
    callee.send_reply(incoming, "200 OK", body=offer(callee))
    accepted = sip["expect"](caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=200, call_id=caller.call_id)
    for leg, signal in ((caller, accepted), (callee, incoming)):
        address, leg.relay_port = media_address(signal.body.encode("ascii"), rtpmap="PCMA/8000",
                                                  telephone_event=True)
        require(address == SBC_IP, "SDP RFC 4733 não anuncia o SBC como relay")
    caller.destination = accepted.fields["to"]
    caller.uri = sip["contact"](accepted.fields)
    caller.route = accepted.fields.get("record-route")
    caller.send_request("ACK", cseq=seq)
    sip["expect"](callee.sip, "ACK", cseq=incoming.fields["cseq"].replace("INVITE", "ACK"),
                  call_id=callee.call_id)


def event_frames(first, ssrc, digit):
    return [
        HEADER.pack(0x80, EVENT_PT | (0x80 if index == 0 else 0), first + index, first * 160, ssrc)
        + struct.pack("!BBH", digit, 10 | (0x80 if duration == 800 else 0), duration)
        for index, duration in enumerate(DURATIONS)
    ]


def exchange_events(calls):
    legs = [leg for call in calls for leg in call.legs]
    sources = {leg.rtp: (SBC_IP, leg.relay_port) for leg in legs}
    events = [[event_frames(call.sequence, call.source_id(side), digit) for side, digit in enumerate(digits)]
              for call, digits in zip(calls, DIGITS, strict=True)]
    for index in range(len(DURATIONS)):
        expected = {}
        for call, frames in zip(calls, events, strict=True):
            for side, packets in enumerate(frames):
                origin, remote = call.legs[side], call.legs[1 - side]
                payload = packets[index]
                origin.rtp.sendto(payload, sources[origin.rtp])
                expected[remote.rtp] = payload
        deadline = time.monotonic() + 0.020
        while True:
            ready, _, _ = select.select(sources, [], [], max(0, deadline - time.monotonic()))
            if not ready:
                break
            for sock in ready:
                payload, sender = sock.recvfrom(8192)
                require(sender == sources[sock] and payload == expected.pop(sock, None),
                        "evento RFC 4733 duplicado, alterado ou recebido em outra chamada")
        require(not expected, "evento RFC 4733 ausente na ponta RTP")
    for call in calls:
        call.sequence += len(DURATIONS)


def exercise_dtmf(layout):
    """Estabelece dois diálogos concorrentes, envia mídia real e drena ambos os sets."""
    require(tuple(daemon.set_id for daemon in layout) == (43, 44), "RFC 4733 exige P4 2×2")
    sys.path.append(str(LAB))
    sip = runpy.run_path(str(LAB / "check-p2-deferred-reinvite-sip.py"))
    inventory = snapshot(tuple(daemon.ng_port for daemon in layout))
    require(not any(inventory.values()), "inventário inicial RFC 4733 não vazio")
    calls, lanes = [], []
    with ExitStack() as stack:
        for index, (daemon, peer) in enumerate(zip(layout, peers_for(layout, 2), strict=True)):
            uac, uas, number = peer
            port = daemon.ng_port
            call = sip["Call"](stack, (uac, uas), ssrc_base=0x12340000 + 4 * index,
                               inventory=lambda port=port: sorted(snapshot((port,))[port]))
            caller = call.legs[0]
            caller.uri = f"sip:{number}@{SBC_IP}:5060"
            caller.destination = f"<{caller.uri}>"
            establish(call, sip)
            observed = snapshot(tuple(inventory))
            session = added_session(inventory, observed, port)
            inventory = observed
            call.session_ids = sorted(inventory[port])
            start = call.sequence
            call.sample("antes-do-evento")
            require(call.received["antes-do-evento"] == [sip["WIDTH"]] * 2, "PCMA antes do evento incompleto")
            calls.append(call)
            lanes.append({
                "ng_port": port, "ng_call_id": session, "pool": [daemon.port_min, daemon.port_max],
                "generation": query_generation(port, session), "sip_call_ids": [leg.call_id for leg in call.legs],
                "peers": [uac, uas], "ports": [leg.rtp.getsockname()[1] for leg in call.legs],
                "relay_ports": [leg.relay_port for leg in call.legs], "ssrcs": [call.source_id(side) for side in range(2)],
                "samples": list(call.samples), "sequence": start, "width": sip["WIDTH"], "digits": list(DIGITS[index]),
            })
        exchange_events(calls)
        for call, lane in zip(calls, lanes, strict=True):
            call.sample("apos-o-evento")
            require(call.received["apos-o-evento"] == [sip["WIDTH"]] * 2, "PCMA após o evento incompleto")
            require(query_generation(lane["ng_port"], lane["ng_call_id"]) == lane["generation"],
                    "geração NG mudou durante o canário")
        for call, lane in zip(calls, lanes, strict=True):
            call.hangup()
            inventory = remove_confirmed(inventory, lane["ng_port"], lane["ng_call_id"])
    return lanes


@dataclass(frozen=True)
class Direction:
    ingress: tuple
    egress: tuple
    expected: list
    digit: int
    width: int


def directions_for(lanes):
    for lane in lanes:
        for side in range(2):
            remote = 1 - side
            start, width = lane["sequence"], lane["width"]
            end = start + width + len(DURATIONS)
            ssrc = lane["ssrcs"][side]

            def audio(begin):
                return [HEADER.pack(0x80, 8, seq, seq * 160, ssrc) + bytes([lane["samples"][side]]) * 160
                        for seq in range(begin, begin + width)]

            digit = lane["digits"][side]
            yield Direction(
                (lane["peers"][side], lane["ports"][side], SBC_IP, lane["relay_ports"][side]),
                (SBC_IP, lane["relay_ports"][remote], lane["peers"][remote], lane["ports"][remote]),
                [*audio(start), *event_frames(start + width, ssrc, digit), *audio(end)], digit, width,
            )


def verify_media(packets, lanes, windows):
    verify_event = runpy.run_path(str(LAB / "sipp" / "check-rfc4733.py"))["verify_event"]
    routes = {}
    for index, direction in enumerate(directions_for(lanes)):
        begin, end = windows[index // 2]
        for route, role in ((direction.ingress, "ingress"), (direction.egress, "egress")):
            require(route not in routes, "tupla RFC 4733 ambígua")
            routes[route] = direction, begin, end, role, []
    endpoints = {(peer, port) for lane in lanes for peer, port in zip(lane["peers"], lane["ports"], strict=True)}
    endpoints.update((SBC_IP, port) for lane in lanes for port in lane["relay_ports"])
    for packet in packets:
        source, target = (packet.src, packet.sport), (packet.dst, packet.dport)
        if source not in endpoints and target not in endpoints:
            continue
        key = (*source, *target)
        require(key in routes, "mídia fora da tupla negociada ou cruzada entre chamadas")
        _, begin, end, _, observed = routes[key]
        require(begin < packet.time < end, "mídia RFC 4733 fora da janela do diálogo")
        observed.append(packet)
    report = []
    for route, (direction, _, _, role, observed) in routes.items():
        require([p.data for p in observed] == direction.expected,
                "mídia PCMA/RFC 4733 perdida, duplicada, fora de ordem ou alterada")
        if role == "egress":
            ingress = routes[direction.ingress][-1]
            require(all(a.time <= b.time for a, b in zip(ingress, observed, strict=True)),
                    "egresso anterior ao ingresso")
            events = []
            for p in observed[direction.width:-direction.width]:
                _, pt, seq, timestamp, _ = HEADER.unpack_from(p.data)
                events.append((seq, timestamp, bool(pt & 0x80), p.data[HEADER.size:]))
            verify_event(events, direction.digit)
            report.append({"tupla": list(route), "digito": direction.digit,
                           "duracao_ms": 100, "pacotes_evento": len(events),
                           "pacotes_pcma": 2 * direction.width})
    return report


def verify_dtmf(packets, lanes, tail_at):
    trace = [packet for packet in packets if packet.time < tail_at]
    ids = {lane["ng_call_id"].encode() for lane in lanes}
    windows = []
    require(len(lanes) == len(ids) == 2 and tuple(tuple(lane["digits"]) for lane in lanes) == DIGITS,
            "chamadas ou dígitos RFC 4733 não são discrimináveis")
    ports = {lane["ng_port"] for lane in lanes}
    require(len(ports) == 2, "dois sets NG distintos são necessários para verificar RFC 4733")
    operations = ng_operations(trace, ids, ports)
    for lane in lanes:
        dialogs, directions = [], []
        for call_id, peer, incoming in zip(lane["sip_call_ids"], lane["peers"], (True, False), strict=True):
            request_route = (peer, SBC_IP) if incoming else (SBC_IP, peer)
            messages = []
            for packet in trace:
                if packet.sport != 5060 or packet.dport != 5060 or call_id.encode() not in sip_values(packet.data, rb"Call-ID|i"):
                    continue
                require(sip_values(packet.data, rb"Call-ID|i") == [call_id.encode()], "Call-ID SIP ambíguo")
                message = parse_sip(packet)
                require((packet.src, packet.dst) == (request_route[::-1] if message.status else request_route),
                        "diálogo RFC 4733 fora da perna SIP negociada")
                messages.append(message)
            invite = step(messages, b"INVITE", 0)
            response = finals(messages, invite, 200)
            ack = confirm(messages, invite, response)
            bye = step(messages, b"BYE", 0)
            finals(messages, bye, 200)
            require(bye.packet.time > ack.packet.time and bye.tags == response.tags and bye.cseq > invite.cseq,
                    "BYE SIP fora do diálogo RFC 4733 estabelecido")
            dialogs.append((invite, response))
            directions.append((ack.packet.time, bye.packet.time))

        left, right = dialogs
        ops = operations.get(lane["ng_call_id"].encode(), [])
        require([op[1][b"command"] for op in ops] == [b"offer", b"answer", b"delete"]
                and all(op[0].dport == lane["ng_port"] for op in ops), "ciclo NG RFC 4733 fora do set esperado")
        offer_relay = relay(ops[0], left[0], right[0], lane["pool"], telephone_event=True)
        answer_relay = relay(ops[1], right[1], left[1], lane["pool"], telephone_event=True)
        require(len(set(lane["relay_ports"])) == 2
                and [answer_relay["relay_port"], offer_relay["relay_port"]] == lane["relay_ports"],
                "portas RTP observadas nas pontas divergem do SDP reescrito ou não são distintas")
        for index, msg in enumerate((left[0], right[1])):
            require(media_address(msg.body, telephone_event=True) == (lane["peers"][index], lane["ports"][index]),
                    "SDP não confirma endereço e porta da ponta RTP")
        left_bye, right_bye = (item[1] for item in directions)
        require(left_bye <= right_bye and left_bye <= ops[2][0].time <= ops[2][2].time < tail_at,
                "DELETE NG RFC 4733 sem BYE precedente")
        windows.append((max(item[0] for item in directions), left_bye))
    return {"lanes": lanes, "directions": verify_media(trace, lanes, windows)}
