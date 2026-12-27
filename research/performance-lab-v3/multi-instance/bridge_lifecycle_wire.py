"""Audita transações SIP e afinidade NG do canário Bridge P4 no fio."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from math import isfinite
import re

from bridge_capture import Packet, media_address, read_ng, sip_values
from bridge_config import SBC_IP


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ident(value):
    if isinstance(value, str):
        value = value.encode()
    require(isinstance(value, bytes) and re.fullmatch(rb"[^\s]+", value), "Call-ID da lane inválido")
    return value


def header(data, field):
    values = sip_values(data, field)
    require(len(values) == 1, f"cabeçalho SIP ausente ou ambíguo: {field!r}")
    return values[0]


def parameter(value, key, *, mandatory=True):
    matches = re.findall(rb"(?i);[ \t]*" + key + rb"=([^;, \t]+)(?=[;, \t]|$)", value)
    require(len(matches) == 1 or not matches and not mandatory, f"parâmetro SIP inválido: {key!r}")
    return matches[0] if matches else b""


def tag(data, field):
    return parameter(header(data, field).rsplit(b">", 1)[-1], b"tag", mandatory=False)


@dataclass(frozen=True)
class SIP:
    packet: Packet
    status: int
    method: bytes
    cseq: int
    via: tuple[bytes, bytes]
    via_line: bytes
    tags: tuple[bytes, bytes]
    uri: bytes
    body: bytes


def parse_sip(packet):
    data = packet.data
    headers, separator, body = data.partition(b"\r\n\r\n")
    require(bool(separator), "mensagem SIP sem terminador")
    line = headers.split(b"\r\n", 1)[0]
    status = re.fullmatch(rb"SIP/2\.0 ([1-6][0-9]{2})(?: .*)?", line)
    request = re.fullmatch(rb"([A-Z]+) ([^ \t]+) SIP/2\.0", line)
    cseq = re.fullmatch(rb"([0-9]{1,10})[ \t]+([A-Z]+)", header(data, b"CSeq"))
    require(bool(cseq and (status or request and request[1] == cseq[2])), "start-line/CSeq SIP inválido")
    require(int(cseq[1]) < 2**31, "número CSeq SIP inválido")
    vias = sip_values(data, rb"Via|v")
    require(bool(vias), "mensagem SIP sem Via")
    top = vias[0].split(b",", 1)[0]
    sent_by = re.match(rb"SIP/2\.0/UDP[ \t]+([^; \t]+)[ \t]*;", top, re.I)
    require(bool(sent_by), "Via SIP UDP inválido")
    branch = parameter(top, b"branch")
    require(branch.startswith(b"z9hG4bK"), "Via SIP sem branch RFC 3261")
    lengths = sip_values(data, rb"Content-Length|l")
    require(not lengths or (len(lengths) == 1 and re.fullmatch(rb"[0-9]{1,10}", lengths[0])
                            and int(lengths[0]) == len(body)), "Content-Length SIP divergente")
    return SIP(packet, int(status[1]) if status else 0, cseq[2], int(cseq[1]),
               (sent_by[1].lower(), branch), top, (tag(data, rb"From|f"), tag(data, rb"To|t")),
               request[2] if request else b"", body)


def step(messages, method, status, number=None):
    choices = [m for m in messages if m.method == method and m.status == status
               and (number is None or m.cseq == number)]
    label = f"{method.decode()} {status or 'request'}"
    require(bool(choices), f"passo SIP ausente: {label}")
    signatures = {(m.cseq, m.via if m.status else m.via_line, m.tags, m.uri, m.body) for m in choices}
    require(len(signatures) == 1, f"passo SIP ambíguo: {label}")
    return min(choices, key=lambda m: m.packet.time)


def finals(messages, request, status):
    choices = [m for m in messages if m.method == request.method and m.cseq == request.cseq
               and m.status >= 200]
    require(all(m.via == request.via and m.status == status for m in choices),
            "resposta SIP final contraditória")
    result = step(choices, request.method, status)
    require(request.packet.time < result.packet.time and result.tags[0] == request.tags[0]
            and result.tags[1] and (not request.tags[1] or result.tags[1] == request.tags[1]),
            "resposta SIP fora da transação ou do diálogo")
    return result


def confirm(messages, invite, response, *, non_2xx=False):
    ack = step(messages, b"ACK", 0, invite.cseq)
    require(ack.packet.time > response.packet.time and ack.tags == response.tags and not ack.body,
            "ACK SIP fora do diálogo ou da ordem")
    expected_branch = ack.via == invite.via
    require(expected_branch == non_2xx and (not non_2xx or
            (ack.uri, ack.via_line) == (invite.uri, invite.via_line)),
            "ACK SIP com Via ou URI incorreta")
    return ack


def cancelled(messages):
    invite = step(messages, b"INVITE", 0)
    ringing = step(messages, b"INVITE", 180, invite.cseq)
    cancel = step(messages, b"CANCEL", 0, invite.cseq)
    cancel_ok = finals(messages, cancel, 200)
    rejected = finals(messages, invite, 487)
    ack = confirm(messages, invite, rejected, non_2xx=True)
    require(invite.packet.time < ringing.packet.time < cancel.packet.time < rejected.packet.time
            and invite.tags[0] and not invite.tags[1] and cancel.tags == invite.tags
            and ringing.via == invite.via and invite.via_line == cancel.via_line
            and ringing.tags == rejected.tags
            and invite.uri == cancel.uri and not ringing.body and not cancel.body and not cancel_ok.body
            and not any(m.method == b"BYE" for m in messages),
            "CANCEL inicial não comprova diálogo early e a transação original")
    return invite, cancel, ack, {"cseq": invite.cseq, "ringing_at": ringing.packet.time,
                                "cancel_at": cancel.packet.time, "cancel_ok_at": cancel_ok.packet.time,
                                "invite_487_at": rejected.packet.time, "ack_at": ack.packet.time}


def sdp_identity(body, codec=None):
    origins = [line for line in body.splitlines() if line.startswith(b"o=")]
    require(len(origins) == 1, "SDP sem origem única")
    origin = re.fullmatch(rb"o=\S+ ([0-9]{1,20}) ([0-9]{1,20}) IN IP4 [0-9.]+", origins[0])
    require(bool(origin), "origem SDP IPv4 inválida")
    directions = {line for line in body.splitlines()
                  if line in (b"a=sendrecv", b"a=sendonly", b"a=recvonly", b"a=inactive")}
    require(not directions or directions == {b"a=sendrecv"}, "SDP Bridge sem mídia bidirecional")
    address = media_address(body) if codec is None else media_address(
        body, payload_type={"PCMA": 8, "G729": 18}[codec], rtpmap=f"{codec}/8000")
    return address, int(origin[1]), int(origin[2])


def active(messages):
    invites = sorted({m.cseq for m in messages if m.method == b"INVITE" and not m.status})
    require(len(invites) == 2, "esperados INVITE inicial e re-INVITE")
    initial, again = [step(messages, b"INVITE", 0, number) for number in invites]
    established, changed = [finals(messages, invite, 200) for invite in (initial, again)]
    initial_ack, changed_ack = [confirm(messages, invite, reply)
                                for invite, reply in ((initial, established), (again, changed))]
    bye = step(messages, b"BYE", 0)
    bye_ok = finals(messages, bye, 200)
    require(initial.tags[0] and not initial.tags[1] and again.tags == established.tags == bye.tags
            and initial.via[1] != again.via[1] and again.cseq < bye.cseq
            and initial_ack.packet.time < again.packet.time < changed_ack.packet.time < bye.packet.time
            and not any(m.method == b"CANCEL" for m in messages),
            "re-INVITE não comprova CSeq crescente, novo branch e diálogo preservado até BYE")
    return ((initial, established, initial_ack), (again, changed, changed_ack)), (bye, bye_ok)


def ng_operations(packets, ids, ports):
    requests = defaultdict(list)
    replies = defaultdict(list)
    for p in packets:
        if p.src != "127.0.0.1" or p.dst != "127.0.0.1":
            continue
        known = p.sport in ports or p.dport in ports
        if not known and p.data.partition(b" ")[2][:1] not in (b"d", b"{"):
            continue
        try:
            cookie, msg = read_ng(p.data)
        except (AttributeError, TypeError, ValueError):
            if known:
                raise ValueError("datagrama inválido em socket NG conhecido") from None
            continue
        if b"command" in msg:
            requests[p.dport, p.sport, cookie].append((p, msg))
        elif b"result" in msg:
            replies[p.sport, p.dport, cookie].append((p, msg))

    operations = defaultdict(list)
    for key, group in requests.items():
        if not any(isinstance(msg.get(b"call-id"), bytes) and msg[b"call-id"] in ids
                   and msg.get(b"command") not in (b"query", b"list", b"statistics") for _, msg in group):
            continue
        request, msg = min(group, key=lambda pair: pair[0].time)
        require(all(other == msg for _, other in group), "cookie NG reutilizado")
        answers = [(p, value) for p, value in replies[key] if p.time >= request.time]
        require(bool(answers), "operação NG sem resposta no mesmo socket")
        confirmed, answer = min(answers, key=lambda pair: pair[0].time)
        require(answer.get(b"result") == b"ok" and all(other == answer for _, other in answers),
                "resposta NG com erro ou replay inconsistente")
        operations[msg[b"call-id"]].append((request, msg, confirmed, answer))
    return {call: sorted(ops, key=lambda op: op[0].time) for call, ops in operations.items()}


def relay(op, origin, forwarded, pool, codecs=(None, None)):
    request, command, reply, response = op
    require(origin.packet.time <= request.time <= reply.time <= forwarded.packet.time,
            "ordem SIP/NG da reescrita SDP inválida")
    original = command.get(b"sdp", b"")
    rewritten = response.get(b"sdp", b"")
    require(isinstance(original, bytes) and isinstance(rewritten, bytes), "oferta/resposta NG sem SDP")
    source, target = sdp_identity(original, codecs[0]), sdp_identity(rewritten, codecs[1])
    address, port = target[0]
    require(source == sdp_identity(origin.body, codecs[0]) and target == sdp_identity(forwarded.body, codecs[1])
            and address == SBC_IP and port % 2 == 0,
            "SDP NG não vincula a reescrita à perna SIP")
    require(pool[0] <= port < pool[1], "porta RTP anunciada fora do pool do daemon")
    result = {"request_at": request.time, "confirmed_at": reply.time, "relay_port": port,
              "original_sdp_session": source[1], "original_sdp_version": source[2]}
    if codecs[0] != codecs[1]:
        result["endpoint"] = list(source[0])
    return result


def verify_lifecycle(packets: list[Packet], lanes: list[dict], tail_at: float,
                     *, transcode: bool = False) -> list[dict]:
    """Lança ValueError se alguma lane não comprovar CANCEL e re-INVITE até a barreira."""
    require(bool(lanes) and isfinite(tail_at), "lanes ou barreira SIP/NG inválidas")
    ids = {}
    ng_ids = set()
    ports = set()
    for lane in lanes:
        ports.add(lane["ng_port"])
        for kind in ("active", "cancelled"):
            ng_id = ident(lane[f"{kind}_ng"])
            require(ng_id not in ng_ids, "Call-ID NG reutilizado entre sessões")
            ng_ids.add(ng_id)
            caller, outbound = map(ident, lane[f"{kind}_sip"])
            require(caller != outbound and caller not in ids and outbound not in ids,
                    "Call-ID SIP reutilizado entre pernas")
            ids[caller] = lane["uac"], SBC_IP
            ids[outbound] = SBC_IP, lane["uas"]

    trace = sorted((p for p in packets if p.time < tail_at), key=lambda p: p.time)
    dialogs = defaultdict(list)
    for p in trace:
        if p.sport != 5060 or p.dport != 5060:
            continue
        call_ids = sip_values(p.data, rb"Call-ID|i")
        known = set(call_ids) & ids.keys()
        if not known:
            continue
        require(len(call_ids) == 1, "mensagem SIP com Call-ID ambíguo")
        call = call_ids[0]
        message = parse_sip(p)
        route = ids[call][::-1] if message.status else ids[call]
        require((p.src, p.dst) == route, "transação SIP fora da perna esperada")
        dialogs[call].append(message)
    ng = ng_operations(trace, ng_ids, ports)

    evidence = []
    offer_codecs = ("PCMA", "G729") if transcode else (None, None)
    for lane in lanes:
        local = {"ng_port": lane["ng_port"], "uac": lane["uac"], "uas": lane["uas"]}
        for kind, verify in (("cancelled", cancelled), ("active", active)):
            sip_ids = tuple(map(ident, lane[f"{kind}_sip"]))
            ng_id = ident(lane[f"{kind}_ng"])
            left, right = (verify(dialogs[call]) for call in sip_ids)
            operations = ng.get(ng_id, [])
            require({op[0].dport for op in operations} == {lane["ng_port"]},
                    "diálogo NG ausente ou mudou de daemon")
            commands = [op[1].get(b"command") for op in operations]
            if kind == "cancelled":
                require(commands == [b"offer", b"delete"], "NG do CANCEL não tem offer/delete exclusivos")
                timeline = relay(operations[0], left[0], right[0], lane["media_ports"], offer_codecs)
                delete, _, ok, _ = operations[1]
                timeout = lane.get("cancel_timeout_s", 5.0)
                require(isfinite(timeout) and timeout > 0, "timeout de CANCEL inválido")
                start = left[1].packet.time
                require(right[3]["ringing_at"] <= left[3]["ringing_at"]
                        and start <= right[1].packet.time and start <= delete.time <= ok.time
                        and ok.time - start < timeout, "DELETE NG do CANCEL fora da janela")
                details = {"offer": timeline, "cancel_at": start, "delete_at": delete.time,
                           "legs": [left[3], right[3]],
                           "delete_confirmed_at": ok.time, "ack_at": [left[2].packet.time, right[2].packet.time]}
                if transcode:
                    details["invite_at"] = left[0].packet.time
            else:
                require(commands == [b"offer", b"answer"] * 2 + [b"delete"],
                        "NG da sessão ativa diverge de dois ciclos offer/answer e DELETE final")
                cycles = []
                for index, (incoming, outgoing) in enumerate(zip(left[0], right[0])):
                    require(outgoing[0].packet.time < outgoing[1].packet.time <= incoming[1].packet.time,
                            "ordem do ciclo SIP nas duas pernas inválida")
                    pool = lane["media_ports"]
                    offer = relay(operations[2 * index], incoming[0], outgoing[0], pool, offer_codecs)
                    answer = relay(operations[2 * index + 1], outgoing[1], incoming[1], pool, offer_codecs[::-1])
                    require(offer["relay_port"] != answer["relay_port"],
                            "duas pernas negociaram a mesma porta de relay")
                    cycle = {"offer": offer, "answer": answer,
                             "cseq": [incoming[0].cseq, outgoing[0].cseq],
                             "ack_at": [incoming[2].packet.time, outgoing[2].packet.time]}
                    if transcode:
                        cycle.update(invite_at=incoming[0].packet.time, answer_at=outgoing[1].packet.time)
                    cycles.append(cycle)
                bye = left[1][0].packet.time
                for operation in ("offer", "answer"):
                    first, second = [cycle[operation] for cycle in cycles]
                    require(first["original_sdp_session"] == second["original_sdp_session"]
                            and first["original_sdp_version"] < second["original_sdp_version"],
                            "ciclo SIP não renovou a versão SDP da sessão ativa")
                require(bye <= right[1][0].packet.time, "BYE egressou antes do BYE recebido")
                delete, _, ok, _ = operations[4]
                require(bye <= delete.time <= ok.time, "DELETE NG ativo antes do BYE")
                cut = local["cancelled"]
                settled = max(cut["delete_confirmed_at"], *cut["ack_at"],
                              *(leg["cancel_ok_at"] for leg in cut["legs"]))
                require(max(cycles[0]["ack_at"]) < cut["cancel_at"] and settled <= left[0][1][0].packet.time,
                        "re-INVITE não pertence à sessão sobrevivente do CANCEL")
                details = {"cycles": cycles, "bye_at": bye, "delete_at": delete.time,
                           "delete_confirmed_at": ok.time}
            local[kind] = {**details, "sip_ids": [call.decode() for call in sip_ids], "ng_id": ng_id.decode()}
        evidence.append(local)
    return evidence
