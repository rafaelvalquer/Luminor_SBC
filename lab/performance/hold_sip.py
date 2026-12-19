"""Meça a janela de diálogos estabelecidos em cada perna SIP da bancada PCMA."""

import argparse
from dataclasses import dataclass
from decimal import Decimal
import json
from math import ceil
from pathlib import Path
import subprocess


UAC = "192.168.56.10"
SBC = "192.168.56.20"
UAS = "192.168.56.30"
LEGS = {"uac": (UAC, SBC), "uas": (SBC, UAS), "direct": (UAC, UAS)}
NANOSECONDS = 1_000_000_000
FIELDS = (
    "frame.time_epoch", "ip.src", "sip.Call-ID", "sip.CSeq.seq", "sip.CSeq.method",
    "sip.Method", "sip.Status-Code", "sip.from.tag", "sip.to.tag", "sip.Via.branch",
)


@dataclass(frozen=True)
class Packet:
    at: int
    source: str
    call_id: str
    seq: int
    method: str
    request: str
    status: int | None
    from_tag: str
    to_tag: str
    branch: str

    @classmethod
    def from_fields(cls, line):
        epoch, source, call_id, seq, method, request, status, from_tag, to_tag, branch = line.split("\t")
        at = Decimal(epoch) * NANOSECONDS
        if not at.is_finite() or at != at.to_integral_value():
            raise ValueError("carimbo SIP sem resolução inteira em nanossegundos")
        if not call_id or not from_tag or not branch:
            raise ValueError("Call-ID, tag de origem ou branch ausente na perna selecionada")
        return cls(int(at), source, call_id, int(seq), method, request,
                   int(status) if status else None, from_tag, to_tag, branch)


@dataclass
class Dialog:
    invite: Packet
    answer: Packet | None = None
    ack: Packet | None = None
    bye: Packet | None = None
    bye_ok: Packet | None = None

    def accept(self, packet):
        """Vincule um evento ao diálogo e indique se ele repete um evento anterior."""
        if packet.from_tag != self.invite.from_tag:
            raise ValueError("Call-ID reutilizado com outra tag de origem")
        if packet.method == "INVITE":
            return self.accept_invite(packet)
        if self.answer is None or packet.to_tag != self.answer.to_tag:
            raise ValueError("ACK ou BYE sem a tag de destino do 200 INVITE")
        if packet.method == "ACK":
            if packet.status is not None or packet.seq != self.invite.seq:
                raise ValueError("ACK não corresponde ao CSeq do INVITE")
            if self.ack is not None:
                return True
            self.ack = packet
            return False
        if packet.method == "BYE":
            return self.accept_bye(packet)
        raise ValueError("método inesperado no cenário de retenção PCMA")

    def accept_invite(self, packet):
        initial = self.invite
        if packet.seq != initial.seq or packet.branch != initial.branch:
            raise ValueError("Call-ID reutilizado com outra transação INVITE")
        if packet.status is None:
            if packet.to_tag:
                raise ValueError("re-INVITE fora do cenário de retenção PCMA")
            return True
        if 100 <= packet.status < 200:
            return False
        if packet.status != 200 or not packet.to_tag:
            raise ValueError("INVITE sem resposta final 200 com tag de destino")
        if self.answer is not None:
            if packet.to_tag != self.answer.to_tag:
                raise ValueError("múltiplos diálogos confirmados pelo mesmo INVITE")
            return True
        self.answer = packet
        return False

    def accept_bye(self, packet):
        if self.ack is None or packet.seq != self.invite.seq + 1:
            raise ValueError("BYE sem ACK anterior ou com CSeq inesperado")
        if packet.status is None:
            if self.bye is not None:
                if packet.branch != self.bye.branch:
                    raise ValueError("mais de uma transação BYE no mesmo diálogo")
                return True
            self.bye = packet
            return False
        if self.bye is None or packet.branch != self.bye.branch:
            raise ValueError("resposta sem a transação BYE correspondente")
        if 100 <= packet.status < 200:
            return False
        if packet.status != 200:
            raise ValueError("BYE sem resposta final 200")
        if self.bye_ok is not None:
            return True
        self.bye_ok = packet
        return False


def validate_direction(packet, origin, target):
    if packet.status is None:
        if packet.source != origin or packet.request != packet.method or not packet.request:
            raise ValueError("requisição SIP fora da perna ou com CSeq divergente")
    elif packet.source != target or packet.request:
        raise ValueError("resposta SIP fora da perna selecionada")


def cohort_rate(timestamps):
    """Taxa medida na fase de estabelecimento, entre o primeiro e o último evento."""
    if len(timestamps) < 2:
        return None
    span = max(timestamps) - min(timestamps)
    return (len(timestamps) - 1) * NANOSECONDS / span if span else None


def analyze(packets, calls, window_seconds, leg="uac", *, capture_skew_ns=0, include_extents=False):
    """Conte somente diálogos com INVITE, resposta, ACK e encerramento comprovados."""
    if calls < 1 or window_seconds < 1:
        raise ValueError("quantidade de chamadas e janela devem ser positivas")
    origin, target = LEGS[leg]
    dialogs = {}
    retransmissions = 0
    last_time = -1
    last_by_call = {}
    inversions = max_skew = 0
    for packet in packets:
        skew = last_time - packet.at
        if skew > capture_skew_ns or packet.at < last_by_call.get(packet.call_id, -1):
            raise ValueError("relógio da captura SIP retrocedeu")
        if skew > 0:
            inversions += 1
            max_skew = max(max_skew, skew)
        last_time = max(last_time, packet.at)
        last_by_call[packet.call_id] = packet.at
        validate_direction(packet, origin, target)
        dialog = dialogs.get(packet.call_id)
        if dialog is None:
            if packet.request != "INVITE" or packet.to_tag:
                raise ValueError("evento SIP sem INVITE inicial na captura")
            dialogs[packet.call_id] = Dialog(packet)
        else:
            retransmissions += dialog.accept(packet)

    if len(dialogs) != calls:
        raise ValueError(f"{len(dialogs)} tentativas SIP únicas de {calls} esperadas")
    completed = [dialog for dialog in dialogs.values() if dialog.bye_ok is not None]
    if len(completed) != calls:
        raise ValueError(f"{len(completed)} de {calls} diálogos com ACK e 200 BYE comprovados")

    # Para uma coorte fixa de N convites, a interseção dos N intervalos é o
    # único patamar com todos os diálogos ativos. O BYE termina o intervalo.
    plateau_start = max(dialog.ack.at for dialog in completed)
    plateau_end = min(dialog.bye.at for dialog in completed)
    width = window_seconds * NANOSECONDS
    if plateau_end - plateau_start < width:
        measured = max(0, plateau_end - plateau_start) / NANOSECONDS
        raise ValueError(f"patamar completo de {measured:.3f} s abaixo da janela de {window_seconds} s")
    window_start = plateau_start + (plateau_end - plateau_start - width) // 2

    latencies = sorted(dialog.answer.at - dialog.invite.at for dialog in completed)
    percentiles = {
        f"p{p}": latencies[ceil(len(latencies) * p / 100) - 1] / 1_000_000
        for p in (50, 95, 99)
    }
    invites = [dialog.invite.at for dialog in completed]
    answers = [dialog.answer.at for dialog in completed]
    extents = {"invite_ns": [min(invites), max(invites)], "answer_ns": [min(answers), max(answers)],
               "invite_200_ns": latencies, "call_ids": list(dialogs)}
    return {
        **({"establishment_extents": extents} if include_extents else {}),
        "window_start_ns": window_start, "window_end_ns": window_start + width,
        "plateau_start_ns": plateau_start, "plateau_end_ns": plateau_end,
        "min_established": calls, "max_established": calls,
        "attempts": len(dialogs), "completed": len(completed), "failed": 0,
        "retransmissions": retransmissions, "invite_200_ms": percentiles,
        **({"capture_time_inversions": inversions, "capture_max_skew_ns": max_skew} if capture_skew_ns else {}),
        "caps_observed": cohort_rate(invites),
        "cps_established_observed": cohort_rate(answers),
    }


def leg_filter(leg, ports):
    origin, target = LEGS[leg]
    origin_port, target_port = ports
    if any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
        raise ValueError("porta SIP inválida")
    forward = f"ip.src == {origin} && ip.dst == {target} && udp.srcport == {origin_port} && udp.dstport == {target_port}"
    reverse = f"ip.src == {target} && ip.dst == {origin} && udp.srcport == {target_port} && udp.dstport == {origin_port}"
    return f"(({forward}) || ({reverse}))"


def sip_decode_args(ports):
    return [arg for port in sorted(set(ports) - {5060}) for arg in ("-d", f"udp.port=={port},sip")]


def verify(path, calls, window_seconds, leg="uac", *, capture_skew_ns=0,
           ports=(5060, 5060), include_extents=False):
    display_filter = f"sip && {leg_filter(leg, ports)}"
    command = ["tshark", "-n", "-r", str(path), "-Y", display_filter, "-T", "fields", "-E", "occurrence=f"]
    command.extend(sip_decode_args(ports))
    for field in FIELDS:
        command.extend(("-e", field))
    rows = subprocess.run(command, capture_output=True, encoding="utf-8", check=True).stdout
    packets = (Packet.from_fields(line) for line in rows.splitlines())
    return analyze(packets, calls, window_seconds, leg, capture_skew_ns=capture_skew_ns,
                   include_extents=include_extents)


def common_window(reports, seconds):
    start = max(report["plateau_start_ns"] for report in reports)
    end = min(report["plateau_end_ns"] for report in reports)
    width = seconds * NANOSECONDS
    if end - start < width:
        raise ValueError("os patamares SIP não têm uma janela comum suficiente")
    chosen = start + (end - start - width) // 2
    return {"window_start_ns": chosen, "window_end_ns": chosen + width,
            "plateau_start_ns": start, "plateau_end_ns": end}


def joint_window(uac, uas, seconds):
    return {**uac, **common_window((uac, uas), seconds), "uas": uas}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--window", type=int, required=True, metavar="SECONDS")
    parser.add_argument("--leg", choices=(*LEGS, "both"), default="uac")
    args = parser.parse_args()
    try:
        if args.leg == "both":
            uac = verify(args.capture, args.calls, args.window, "uac")
            uas = verify(args.capture, args.calls, args.window, "uas")
            report = joint_window(uac, uas, args.window)
        else:
            report = verify(args.capture, args.calls, args.window, args.leg)
    except (ArithmeticError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Falha na análise da perna SIP {args.leg}: {exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
