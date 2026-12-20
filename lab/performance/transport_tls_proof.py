"""Correlacione as duas conexões mTLS do laboratório e as PDUs SIP nos endpoints."""
import re
import subprocess

from hold_sip import SBC, UAC, UAS
from transport_cohort_proof import messages


def endpoints(source, target, sport, dport):
    if source in (UAC, SBC) and (target, dport) == (SBC, 5070):
        return UAC, SBC
    if target in (UAC, SBC) and (source, sport) == (SBC, 5070):
        return SBC, UAC
    # O proxy de saída se conecta ao SIPp no mesmo namespace e no endereço do UAS.
    if (source, target, dport) == (UAS, UAS, 5071):
        return SBC, UAS
    if (source, target, sport) == (UAS, UAS, 5071):
        return UAS, SBC
    raise ValueError("Fluxo SIP claro fora dos endpoints e portas dos proxies autorizados")


def clear_messages(capture):
    return messages(capture, decode_as=("-d", "tcp.port==5070,sip", "-d", "tcp.port==5071,sip"),
                    display="sip && (tcp.port == 5070 || tcp.port == 5071)", via="TLS", map_endpoints=endpoints)


def check_handshakes(rows, log):
    streams = {}
    for row in rows:
        stream, src, dst, sport, dport, hello, version, record = row.split("\t")
        pair = src, dst
        if pair in ((UAC, SBC), (SBC, UAC)):
            leg, server = "ingresso", SBC
        elif pair in ((SBC, UAS), (UAS, SBC)):
            leg, server = "egresso", UAS
        else:
            raise ValueError("Stream TLS fora das pernas autorizadas")
        if (sport if src == server else dport) != "5061":
            raise ValueError("Porta do servidor TLS divergente da fixture")
        state = streams.setdefault(stream, dict(perna=leg, client_hello=0, server_hello=0, dados=set()))
        if state["perna"] != leg:
            raise ValueError("Um stream TLS abrange as duas pernas")
        types = hello.split(",")
        if "1" in types:
            if src == server:
                raise ValueError("ClientHello na direção incorreta")
            state["client_hello"] += types.count("1")
        if "2" in types:
            if src != server or version not in ("0x0304", "772"):
                raise ValueError("ServerHello sem seleção TLS 1.3")
            state["server_hello"] += types.count("2")
        if "23" in record.split(","):
            state["dados"].add(src)
    counts = dict(ingresso=0, egresso=0)
    for state in streams.values():
        leg = state["perna"]
        if state["client_hello"] != 1 or state["server_hello"] != 1 or len(state["dados"]) != 2:
            raise ValueError("Handshake ou registros cifrados bidirecionais incompletos")
        counts[leg] += 1
    accepted = dict(ingresso=0, egresso=0)
    for line in log.splitlines():
        if line == "READY":
            continue
        ingress = re.fullmatch(r"TLS TLSv1\.3 \('192\.168\.56\.(?:10|20)', [0-9]+\) -> 192\.168\.56\.20:5061", line)
        egress = re.fullmatch(r"TLS TLSv1\.3 \('192\.168\.56\.20', [0-9]+\) -> 192\.168\.56\.30:5071", line)
        if not ingress and not egress:
            raise ValueError("Conexão TLS rejeitada ou não identificada pelo proxy da fixture")
        accepted["ingresso" if ingress else "egresso"] += 1
    if min(counts.values()) < 1 or counts != accepted:
        raise ValueError("Logs e captura TLS divergentes nas duas pernas")
    return {"versao_negociada": "TLS 1.3", "streams_confirmados_por_perna": counts,
            "verificacao_de_certificado": "CA efêmera dedicada, certificado exigido em cada servidor"}


def verify_tls(capture, proxy_log):
    display = "tcp.port == 5061 && !(tcp.port == 5070 || tcp.port == 5071)"
    fields = ("tcp.stream", "ip.src", "ip.dst", "tcp.srcport", "tcp.dstport", "tls.handshake.type",
              "tls.handshake.extensions.supported_version", "tls.record.opaque_type")
    command = ["tshark", "-n", "-2", "-r", str(capture), "-d", "tcp.port==5061,tls", "-Y", display, "-T", "fields"]
    for field in fields:
        command.extend(("-e", field))
    rows = subprocess.check_output(command, text=True).splitlines()
    return check_handshakes(rows, proxy_log.read_text())
