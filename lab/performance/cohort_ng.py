"""Reconcilie o ciclo de cada sessão NG às duas pernas SIP de uma coorte local."""
from pathlib import Path
import runpy

from bridge_internal_latency import collect, sdp_port
from hold_sip import SBC, UAC, UAS


def verify_ng_lifecycle(capture, ng_port, caller_relays, callee_relays, sample_ports):
    """Confira offer, answer e delete com seus cookies, Call-ID NG, SDP e cronologia."""
    calls = len(sample_ports)
    relays = set(caller_relays.values()) | set(callee_relays.values())
    if (not calls or len(caller_relays) != calls or len(callee_relays) != calls
            or len(relays) != 2 * calls):
        raise ValueError("Portas locais SDP ausentes ou compartilhadas na coorte")
    decode = runpy.run_path(str(Path(__file__).resolve().parents[1] / "check-p7-media-call-correlation.py"))["decode"]
    with capture.open("rb") as source:
        _, _, requests, replies = collect(source, ng_port)

    sessions = {call: {} for call in sample_ports}
    stages = ("offer", "answer", "delete")
    for cookie, request in requests.items():
        message = decode(request.payload)
        stage = message.get("command")
        if stage not in stages:
            continue
        call = message.get("call-id")
        response = replies.get(cookie)
        if (call not in sessions or stage in sessions[call] or response is None
                or request.ambiguous or response.ambiguous or request.stamp >= response.stamp):
            raise ValueError("Transação NG desconhecida, repetida, ambígua ou sem resposta posterior")
        result = decode(response.payload)
        if result.get("result") != "ok" or "warning" in result:
            raise ValueError(f"Resposta NG inválida para {stage}")
        tx = {"inicio": request.stamp, "fim": response.stamp}
        if stage != "delete":
            host = UAC if stage == "offer" else UAS
            tx["origem"] = sdp_port(message["sdp"].encode(), host.encode())
            tx["relay"] = sdp_port(result["sdp"].encode(), SBC.encode())
        sessions[call][stage] = tx

    proof = {}
    covered = set()
    for call, mutations in sessions.items():
        if mutations.keys() != set(stages):
            raise ValueError("Sessão NG sem offer, answer e delete completos")
        offer, answer, delete = (mutations[stage] for stage in stages)
        if not (offer["fim"] < answer["inicio"] and answer["fim"] < delete["inicio"]):
            raise ValueError("Cronologia das mutações NG inválida")
        caller, callee = offer["origem"], answer["origem"]
        # A oferta reescrita anuncia o relay ao UAS, e a resposta reescrita anuncia o relay ao UAC.
        to_caller, to_callee = answer["relay"], offer["relay"]
        pair = {to_caller, to_callee}
        if (caller_relays.get(caller) != to_caller or callee_relays.get(callee) != to_callee
                or len(pair) != 2 or pair != set(sample_ports[call]) or pair & covered):
            raise ValueError("As portas SIP e NG não identificam as duas pernas da mesma sessão")
        covered.update(pair)
        proof[call] = {"porta_uac": caller, "porta_uas": callee, "relay_uac": to_caller,
                       "relay_uas": to_callee, "indices_pacotes_ipv4_ng_base_zero": {
                           stage: [tx["inicio"][1], tx["fim"][1]] for stage, tx in mutations.items()}}
    if covered != relays:
        raise ValueError("Cobertura NG das portas SDP incompleta")
    return proof
