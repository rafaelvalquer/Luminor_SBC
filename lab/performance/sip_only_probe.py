"""Sondas UDP IPv4 do candidato com SDP sem fluxo de mídia ativo."""
import argparse
import json
from pathlib import Path
import re
import runpy
from select import select
import socket
import sys
from time import monotonic, sleep
from uuid import uuid4

from hold_sip import SBC, UAC, UAS, verify
from rc2_report import rows
from rc2_runner import digest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lab"))
from rtpengine_ng import request
from sip_cancel import reply_fields, wire

DECODE = runpy.run_path(str(ROOT / "lab/check-p7-media-call-correlation.py"))["decode"]
MODES = ("sem-m", "porta-zero")
PROBE_SECONDS = 6


def sdp(address, mode):
    base = f"v=0\r\no=lab 1 1 IN IP4 {address}\r\ns=Luminor\r\nc=IN IP4 {address}\r\nt=0 0\r\n"
    return base + ("m=audio 0 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n" if mode == "porta-zero" else "")


def media_lines(payload):
    _, _, body = payload.partition(b"\r\n\r\n")
    content_type = reply_fields(payload).get("content-type", "").split(":", 1)[-1].strip().lower()
    if content_type != "application/sdp" or not body.startswith(b"v=0\r\n"):
        return None
    return [line.decode("ascii") for line in body.splitlines() if line.startswith(b"m=")]


def expected_media_lines(mode):
    return ["m=audio 0 RTP/AVP 8"] if mode == "porta-zero" else []


def via(address, branch):
    return f"Via: SIP/2.0/UDP {address}:5060;branch=z9hG4bK{branch};rport"


def contact_uri(header):
    value = header.split(":", 1)[1].strip()
    return value.split("<", 1)[1].split(">", 1)[0] if "<" in value else value


def dial(mode):
    token = uuid4().hex
    call_id = f"Call-ID: {token}@{UAC}"
    sender = f"From: <sip:6000@{UAC}>;tag={token}"
    target = f"sip:7000@{SBC}:5060"
    initial_via = via(UAC, token)
    invite = wire([f"INVITE {target} SIP/2.0", initial_via, sender, call_id, f"To: <{target}>", "CSeq: 1 INVITE",
                   "Max-Forwards: 70", f"Contact: <sip:6000@{UAC}:5060>", "Content-Type: application/sdp"],
                  sdp(UAC, mode))
    end = monotonic() + PROBE_SECONDS
    bye_due = None
    bye = None
    ack = None
    final = None
    sent_replies = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as caller, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as callee:
        caller.bind((UAC, 5060))
        callee.bind((UAS, 5060))
        for sock in (caller, callee):
            sock.connect((SBC, 5060))
        caller.send(invite)
        while monotonic() < end:
            now = monotonic()
            if bye_due is not None and now >= bye_due:
                caller.send(bye)
                bye_due = None
            available, _, _ = select([caller, callee], [], [], .05)
            for sock in available:
                payload = sock.recv(65535)
                head = payload.split(b"\r\n", 1)[0]
                fields = reply_fields(payload)
                if sock is callee and head.startswith((b"INVITE ", b"BYE ")):
                    key = fields["call-id"], fields["cseq"], fields["via"]
                    if key not in sent_replies:
                        to = fields["to"]
                        if ";tag=" not in to:
                            to += ";tag=luminor-sip-only"
                        lines = [fields["via"], fields["from"], to, fields["call-id"], fields["cseq"]]
                        if head.startswith(b"INVITE "):
                            if media_lines(payload) == expected_media_lines(mode):
                                response = wire(["SIP/2.0 200 OK", *lines, f"Contact: <sip:7000@{UAS}:5060>",
                                                 "Content-Type: application/sdp"], sdp(UAS, mode))
                            else:
                                response = wire(["SIP/2.0 488 Not Acceptable Here", *lines])
                        else:
                            response = wire(["SIP/2.0 200 OK", *lines])
                        sent_replies[key] = response
                    callee.send(sent_replies[key])
                if sock is not caller or fields.get("call-id") != call_id or not head.startswith(b"SIP/2.0 "):
                    continue
                code = int(head.split(b" ", 2)[1])
                cseq = fields["cseq"].split(":", 1)[1].split()
                if cseq == ["1", "INVITE"] and code >= 200:
                    if final is None:
                        final = code
                        contact = target
                        ack_via = initial_via
                        if code < 300:
                            contact = contact_uri(fields["contact"])
                            ack_via = via(UAC, uuid4().hex)
                            bye = wire([f"BYE {contact} SIP/2.0", via(UAC, uuid4().hex), sender, fields["to"],
                                        call_id, "CSeq: 2 BYE", "Max-Forwards: 70"])
                            bye_due = monotonic() + 1.3
                        else:
                            end = min(end, monotonic() + .35)
                        ack = wire([f"ACK {contact} SIP/2.0", ack_via, sender, fields["to"], call_id, "CSeq: 1 ACK",
                                    "Max-Forwards: 70"])
                    if code == final:
                        caller.send(ack)
                if cseq == ["2", "BYE"] and code >= 200:
                    end = min(end, monotonic() + .15)


def observations(packets, mode):
    responses = []
    uas_responses = []
    invites = {}
    answers = {}
    negative_acks = set()
    ng_commands = []
    ng_errors = []
    media = {"rtp": 0, "rtcp": 0, "outro_udp": 0}
    aliases = {UAC, SBC, UAS}
    for src, dst, sport, dport, payload in packets:
        if src == dst == "127.0.0.1" and "2223" in (sport, dport):
            _, separator, body = payload.partition(b" ")
            if not separator:
                raise ValueError("Datagrama NG sem cookie")
            ng = DECODE(body)
            if dport == "2223":
                ng_commands.append(ng["command"])
            elif ng.get("result") == "error":
                ng_errors.append(ng.get("error-reason", "sem motivo"))
            continue
        if src not in aliases or dst not in aliases:
            continue
        if (sport, dport) != ("5060", "5060"):
            kind = "outro_udp"
            if len(payload) >= 8 and payload[0] >> 6 == 2:
                kind = "rtcp" if 192 <= payload[1] <= 223 else "rtp"
            media[kind] += 1
            continue
        head = payload.split(b"\r\n", 1)[0]
        fields = reply_fields(payload)
        if "cseq" not in fields or "call-id" not in fields:
            continue
        cseq = fields["cseq"].split(":", 1)[1].split()
        branch = re.search(r";branch=([^;,\s]+)", fields["via"], re.IGNORECASE)
        if not branch:
            raise ValueError("Mensagem SIP sem branch na sonda")
        dialog = (fields["call-id"], fields["from"], branch[1], cseq[0])
        if head.startswith(b"INVITE "):
            invites[src, dst] = (media_lines(payload), dialog)
        elif head.startswith(b"ACK ") and (src, dst) == (UAC, SBC):
            negative_acks.add((dialog, fields["to"]))
        elif head.startswith(b"SIP/2.0 ") and cseq[1] == "INVITE":
            status = int(head.split(b" ", 2)[1])
            if (src, dst) == (SBC, UAC):
                responses.append((status, dialog, fields["to"]))
            elif (src, dst) == (UAS, SBC):
                uas_responses.append(status)
            if status == 200:
                answers[src, dst] = media_lines(payload)
    incoming = invites.get((UAC, SBC))
    if incoming is None or incoming[0] != expected_media_lines(mode):
        raise ValueError("Oferta da sonda ausente ou divergente na captura")
    matched = [(code, dialog, to) for code, dialog, to in responses if dialog == incoming[1]]
    finals = {code for code, _, _ in matched if code >= 200}
    if len(finals) > 1:
        raise ValueError("Sonda recebeu respostas finais conflitantes")
    final = next(iter(finals), None)
    egress = invites.get((SBC, UAS))
    expected = expected_media_lines(mode)
    confirmed_sdp = (egress is not None and egress[0] == expected
                     and answers.get((SBC, UAC)) == answers.get((UAS, SBC)) == expected)
    return {"sip_respostas_uac": list(dict.fromkeys(code for code, _, _ in matched)),
            "sip_final_uac": final, "invite_chegou_ao_uas": egress is not None,
            "sip_respostas_uas": list(dict.fromkeys(uas_responses)),
            "oferta_uas_linhas_m": egress[0] if egress is not None else None,
            "sdp_pernas_sem_midia": confirmed_sdp,
            "ack_negativo_uac": any(code >= 300 and (dialog, to) in negative_acks for code, dialog, to in matched),
            "ng_comandos": ng_commands, "ng_erros": ng_errors, "pacotes": media}


def classification(evidence, sessions, complete):
    final = evidence["sip_final_uac"]
    if final is None:
        return "SEM_RESPOSTA_FINAL"
    if final >= 300:
        return "REJEITADO_NO_RUNTIME_TESTADO" if evidence["ack_negativo_uac"] else "NEGATIVA_SEM_ACK"
    if not complete or not evidence["sdp_pernas_sem_midia"] or any(evidence["pacotes"].values()):
        return "SIP_ESTABELECIDO_SEM_PROVA_COMPLETA"
    if any(sessions.values()) or {"offer", "answer"}.intersection(evidence["ng_comandos"]):
        return "SIP_ESTABELECIDO_COM_ATIVIDADE_NG"
    return "PASS_SIP_ONLY_FUNCIONAL"


def wait_drain():
    limit = monotonic() + 20
    while True:
        state = request("list")
        if not state["calls"] or monotonic() >= limit:
            return state
        sleep(.25)


def report(mode):
    capture = Path("call.pcap")
    log = Path("capture.log")
    if not re.search(r"(?m)^0 packets dropped by kernel$", log.read_text(encoding="utf-8")):
        raise ValueError("Captura não comprovou zero descartes")
    evidence = observations(((src, dst, sport, dport, bytes.fromhex(data.replace(":", "")))
                             for src, dst, sport, dport, data in rows(
                                 capture, "udp", ("ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
                             )), mode)
    files = [Path(f"ng-{stage}.json") for stage in ("before", "after", "drain")]
    ng = [json.loads(path.read_bytes()) for path in files]
    if any(state["result"] != "ok" or state["limit_reached"] for state in ng):
        raise ValueError("Lista NG inválida ou truncada")
    sessions = dict(zip(("antes", "apos", "apos_drenagem"), (len(state["calls"]) for state in ng), strict=True))
    if sessions["antes"]:
        raise ValueError("O namespace iniciou com sessões NG")
    complete = False
    error = None
    if evidence["sip_final_uac"] == 200:
        try:
            verify(capture, 1, 1, "uac")
            verify(capture, 1, 1, "uas")
            complete = True
        except ValueError as exc:
            error = str(exc)
    return {**evidence, "sonda": mode, "status": classification(evidence, sessions, complete),
            "dialogos_completos": complete, "erro_dialogo": error,
            "sessoes_ng": sessions, "captura_descartes": 0,
            "sha256": {path.name: digest(path) for path in (capture, log, *files, Path("runtime.index"))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("acao", choices=("dial", "wait-drain", "report"))
    parser.add_argument("modo", choices=MODES, nargs="?")
    args = parser.parse_args()
    if args.acao == "wait-drain":
        print(json.dumps(wait_drain(), indent=2))
    elif args.modo is None:
        parser.error("indique sonda sem-m ou porta-zero")
    elif args.acao == "dial":
        dial(args.modo)
    else:
        print(json.dumps(report(args.modo), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
