"""Exercite quatro classes Contact Center no mesmo runtime SIP/RTP isolado."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import time


LAB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LAB))
from rtpengine_ng import request

FIXTURE = runpy.run_path(str(LAB / "check-p7-media-concurrent-fixture.py"))
SIP = FIXTURE["SIP"]
SBC = SIP["SBC"][0]
LANES = {
    "normal": ("192.168.56.10", "192.168.56.30"),
    "failover": ("192.168.56.11", "192.168.56.31", "192.168.56.32"),
    "rejeicao": ("192.168.56.12", "192.168.56.33"),
    "cancel": ("192.168.56.13", "192.168.56.34"),
}


def profile():
    trunks, routes, groups = [], [], {}
    for index, addresses in enumerate(LANES.values()):
        labels = [f"origem_{index}", f"primario_{index}", f"alternativo_{index}"][:len(addresses)]
        for position, (label, address) in enumerate(zip(labels, addresses)):
            trunks.append({"id": label, "direction": "outbound" if position else "inbound",
                           "address": address, "port": 5060})
        route = {"inbound": labels[0], "number": "7000"}
        if len(labels) == 2:
            route["outbound"] = labels[1]
        else:
            group = "contact_center"
            route["route_group"] = group
            groups[group] = {
                "strategy": "priority", "currency": "BRL",
                "members": [{"trunk": label, "priority": priority, "cost_micros_per_minute": priority * 10}
                            for priority, label in enumerate(labels[1:], 1)],
                "failover": {"retries": 1, "responses": [503]},
            }
        routes.append(route)
    return {"listener": SBC, "trunks": trunks, "routes": routes, "route_groups": groups}


def check_namespace():
    if not __debug__:
        raise ValueError("A fixture exige asserções Python ativas")
    if os.readlink("/proc/self/ns/net") == os.readlink("/proc/1/ns/net"):
        raise ValueError("Use um namespace descartável de rede")
    links = json.loads(subprocess.check_output(["ip", "-j", "address", "show"]))
    if len(links) != 1 or links[0]["ifname"] != "lo":
        raise ValueError("A sonda exige namespace com apenas loopback")
    expected = {"127.0.0.1", SBC, *(a for addresses in LANES.values() for a in addresses)}
    observed = {row["local"] for row in links[0].get("addr_info", []) if row["family"] == "inet"}
    if observed != expected or any(
        subprocess.check_output(["ip", f"-{family}", "route", "show", "table", "all", "default"]).strip()
        for family in (4, 6)
    ):
        raise ValueError("Os endereços ou as rotas do namespace divergem da bancada")


def wait_sessions(expected):
    deadline = time.monotonic() + 2
    while set(request("list")["calls"]) != expected:
        if time.monotonic() >= deadline:
            raise ValueError("Sessões NG remanescentes divergem dos diálogos ativos")
        time.sleep(.025)


def new_session(before):
    after = set(request("list")["calls"])
    if not before <= after or len(after - before) != 1:
        raise ValueError("A oferta não criou exatamente uma sessão NG independente")
    return next(iter(after - before))


def signature(identifier):
    return sha256(identifier.encode()).hexdigest()


class Pending:
    def __init__(self, stack, endpoints, *, already_active):
        self.caller, self.peer = [SIP["Leg"](stack, index, endpoints) for index in range(2)]
        self.cseq, self.branch = self.caller.send_request("INVITE", body=self.caller.sdp("sendrecv"))
        self.invite = SIP["forwarded_invite"](self.caller, self.peer)
        SIP["validate_sdp"](self.invite.body, "sendrecv")
        self.ng_id = new_session(already_active)
        self.egress = self.invite.fields["call-id"]
        self.egress_cseq = self.invite.fields["cseq"]

    def caller_final(self, kind, status):
        return SIP["expect"](self.caller.sip, "SIP/2.0", cseq=f"{self.cseq} {kind}",
                             status=status, call_id=self.caller.call_id)

    def ack(self, final):
        self.caller.destination = final.fields["to"]
        self.caller.send_request("ACK", cseq=self.cseq, branch=self.branch)
        ack = SIP["expect"](self.peer.sip, "ACK", cseq=self.egress_cseq.replace("INVITE", "ACK"),
                            call_id=self.egress)
        if ack.fields["via"] != self.invite.fields["via"]:
            raise ValueError("ACK egressivo diverge da transação INVITE")

    def reject(self):
        self.peer.send_reply(self.invite, "486 Busy Here")
        self.ack(self.caller_final("INVITE", 486))
        return self.evidence(486)

    def cancel(self):
        self.peer.send_reply(self.invite, "180 Ringing")
        self.caller_final("INVITE", 180)
        self.caller.send_request("CANCEL", cseq=self.cseq, branch=self.branch)
        cancel = SIP["expect"](self.peer.sip, "CANCEL", cseq=self.egress_cseq.replace("INVITE", "CANCEL"),
                               call_id=self.egress)
        if cancel.fields["via"] != self.invite.fields["via"]:
            raise ValueError("CANCEL egressivo diverge da transação INVITE")
        self.peer.send_reply(cancel, "200 OK")
        self.peer.send_reply(self.invite, "487 Request Terminated")
        replies = {}
        deadline = time.monotonic() + 4
        expected = {f"{self.cseq} INVITE": 487, f"{self.cseq} CANCEL": 200}
        while replies.keys() != expected.keys():
            response = SIP["Message"].receive(self.caller.sip, max(0, deadline - time.monotonic()))
            if response.status is not None and response.status < 200:
                continue
            seq = response.fields["cseq"]
            if response.fields["call-id"] != self.caller.call_id or seq not in expected or response.status != expected[seq]:
                raise ValueError(f"Resposta inesperada na transação CANCEL: {response.start}")
            if seq not in replies and seq.endswith(" INVITE"):
                self.ack(response)
            replies[seq] = response.status
        return self.evidence(487) | {"cancel_sip": 200}

    def evidence(self, status):
        return {"invite_sip": status, "ingresso_sha256": signature(self.caller.call_id),
                "egresso_sha256": signature(self.egress), "ng_sha256": signature(self.ng_id)}


def sample(call, expected):
    call.session_ids = expected
    call.sample("simultaneo")
    if call.received["simultaneo"] != [SIP["WIDTH"]] * 2:
        raise ValueError("RTP bidirecional incompleto no patamar com os dois diálogos")


def batch():
    with ExitStack() as stack:
        normal = SIP["Call"](stack, LANES["normal"])
        retry = FIXTURE["Lane"](stack, LANES["failover"], 0x12340102)
        retry.offer()
        normal.establish()
        normal_id = new_session({retry.ng_id})
        retry.retry()
        retry.answer()
        active = {retry.ng_id, normal_id}
        wait_sessions(active)
        reject = Pending(stack, LANES["rejeicao"], already_active=active)
        cancel = Pending(stack, LANES["cancel"], already_active=active | {reject.ng_id})
        rejected = reject.reject()
        wait_sessions(active | {cancel.ng_id})
        cancelled = cancel.cancel()
        wait_sessions(active)
        sample(normal, active)
        retry.sample("simultaneo", active=active, quiet=normal.legs + [reject.peer, cancel.peer])
        normal.hangup()
        wait_sessions({retry.ng_id})
        retry.finish(surviving=set())
        primary = retry.first.fields["call-id"]
        alternate = retry.second.fields["call-id"]
        return {
            "normal": {"invite_sip": 200, "bye_sip": 200, "rtp": normal.received,
                       "ingresso_sha256": signature(normal.legs[0].call_id),
                       "egresso_sha256": signature(normal.legs[1].call_id), "ng_sha256": signature(normal_id)},
            "failover": {"primario_sip": 503, "alternativo_sip": 200, "bye_sip": 200, "rtp": retry.call.received,
                         "ingresso_sha256": signature(retry.caller.call_id), "ng_sha256": signature(retry.ng_id),
                         "primario_sha256": signature(primary), "alternativo_sha256": signature(alternate)},
            "rejeicao": rejected, "cancel": cancelled,
        }


def paced_parameters(rounds, period_ms):
    if not 500 <= period_ms <= 5000:
        raise ValueError("O período entre rajadas deve estar entre 500 e 5000 ms")
    if not 10_000 <= rounds * period_ms <= 60_000:
        raise ValueError("A janela com cadência deve durar entre 10 e 60 s")


def paced_batches(rounds, period_ms):
    period = period_ms * 1_000_000
    tolerance = min(25_000_000, period // 20)
    origin = time.monotonic_ns()
    records, timing = [], []
    for index in range(rounds):
        deadline = origin + index * period
        remaining = deadline - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / 1_000_000_000)
        started = time.monotonic_ns()
        late = started - deadline
        if not 0 <= late <= tolerance:
            raise ValueError(f"Rajada {index + 1} perdeu a janela de partida ({late / 1_000_000:.3f} ms)")
        records.append(batch())
        finished = time.monotonic_ns()
        if finished >= deadline + period:
            raise ValueError(f"Rajada {index + 1} terminou após a próxima janela")
        timing.append({"atraso_inicio_ms": late / 1_000_000, "duracao_ms": (finished - started) / 1_000_000})
    deadline = origin + rounds * period
    remaining = deadline - time.monotonic_ns()
    if remaining > 0:
        time.sleep(remaining / 1_000_000_000)
    end = time.monotonic_ns()
    if not 0 <= end - deadline <= tolerance:
        raise ValueError("A duração observada da janela divergiu da cadência planejada")
    elapsed = (end - origin) / 1_000_000_000
    return records, elapsed, {"tipo": "rajadas_periodicas", "tentativas_por_rajada": len(LANES),
                              "periodo_ms": period_ms, "janela_planejada_s": rounds * period_ms / 1000,
                              "tolerancia_partida_ms": tolerance / 1_000_000, "rajadas": timing}


def drive(rounds, period_ms=None):
    if period_ms is not None:
        paced_parameters(rounds, period_ms)
    check_namespace()
    wait_sessions(set())
    if period_ms is None:
        start = time.monotonic()
        records = [batch() for _ in range(rounds)]
        elapsed = time.monotonic() - start
    else:
        records, elapsed, timing = paced_batches(rounds, period_ms)
    ingress = [row["ingresso_sha256"] for record in records for row in record.values()]
    if len(set(ingress)) != 4 * rounds:
        raise ValueError("Call-ID de ingresso reaproveitado na série")
    result = {"rodadas": records, "tentativas": len(ingress), "estabelecidas": 2 * rounds,
              "rejeitadas": rounds, "canceladas": rounds,
              "duracao_s": elapsed, "sessoes_ng_finais": 0}
    if period_ms is not None:
        result["cadencia"] = {**timing, "tentativas_por_s": result["tentativas"] / elapsed,
                              "estabelecimentos_por_s": result["estabelecidas"] / elapsed}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--perfil", type=Path)
    parser.add_argument("--rodadas", type=int, default=1, metavar="1-32")
    parser.add_argument("--periodo-ms", type=int,
                        help="intervalo entre rajadas de quatro tentativas, para uma janela de 10 a 60 s")
    args = parser.parse_args()
    max_rounds = 16 if args.periodo_ms is None else 32
    if not 1 <= args.rodadas <= max_rounds:
        parser.error(f"--rodadas exige de 1 a {max_rounds} nesse modo")
    if args.periodo_ms is not None:
        if args.perfil:
            parser.error("--periodo-ms exige execução do gerador")
        try:
            paced_parameters(args.rodadas, args.periodo_ms)
        except ValueError as error:
            parser.error(str(error))
    if args.perfil:
        with args.perfil.open("x", encoding="utf8") as output:
            print(json.dumps(profile(), indent=2), file=output)
    else:
        print(json.dumps(drive(args.rodadas, args.periodo_ms), indent=2))


if __name__ == "__main__":
    main()
