"""Correlacione as PDUs SIP, NG e os quatro fluxos de cada sessão com o áudio dos receptores."""
from collections import defaultdict
from pathlib import Path
import re
import runpy
import subprocess
import xml.etree.ElementTree as ET

from bridge_internal_latency import NG_PORT, collect
from hold_sip import FIELDS, SBC, UAC, UAS, Packet
from rc2_routed_media import Leg, Stream, media_packets
from rc2_runner import ROOT
from secure_cohort_media import FRAMES, PROFILES, relay_sdp
from transport_cohort_proof import signaling, value
from transport_tls_proof import endpoints


def messages(path, secure):
    cmd = ["tshark", "-n", "-2", "-r", str(path), "-o", "tcp.desegment_tcp_streams:TRUE",
           "-o", "sip.desegment_headers:TRUE", "-o", "sip.desegment_body:TRUE",
           "-d", "tcp.port==5070,sip", "-d", "tcp.port==5071,sip",
           "-Y", "sip && (tcp.port == 5070 || tcp.port == 5071)", "-T", "pdml"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as tshark:
        try:
            for _, node in ET.iterparse(tshark.stdout):
                if node.tag != "packet":
                    continue
                pair = endpoints(value(node, "ip.src"), value(node, "ip.dst"),
                                 int(value(node, "tcp.srcport")), int(value(node, "tcp.dstport")))
                host = UAC if UAC in pair else UAS
                for sip in node.findall("proto[@name='sip']"):
                    if value(sip, "sip.Via.transport") != "TLS":
                        raise ValueError("Via sem TLS na captura SIP")
                    fields = [value(sip, name) for name in FIELDS[2:]]
                    msg = Packet.from_fields("\t".join([value(node, "frame.time_epoch"), pair[0], *fields]))
                    port = None
                    sdp = sip.find(".//proto[@name='sdp']")
                    if sdp is not None:
                        addresses = [f.get("show") for f in sdp.findall(".//field[@name='sdp.connection_info']")]
                        media = [f.get("show") for f in sdp.findall(".//field[@name='sdp.media']")]
                        protocol = "RTP/SAVP" if secure[host] else "RTP/AVP"
                        match = re.fullmatch(rf"audio ([0-9]+) {protocol} 8", media[0]) if len(media) == 1 else None
                        if addresses != [f"IN IP4 {pair[0]}"] or not match:
                            raise ValueError("Descrição SDP da captura divergente da perna")
                        port = int(match[1])
                    yield pair[1], msg, port
                node.clear()
            if tshark.wait():
                raise ValueError("Falha ao ler sinalização mTLS dos endpoints")
        finally:
            if tshark.poll() is None:
                tshark.kill()


def ng_lifecycle(capture, rows, secure):
    decode = runpy.run_path(str(ROOT / "lab/check-p7-media-call-correlation.py"))["decode"]
    with capture.open("rb") as stream:
        _, _, requests, replies = collect(stream, NG_PORT)
    mutations = defaultdict(dict)
    key_owners = {}
    for cookie, request in requests.items():
        data = decode(request.payload)
        command = data.get("command")
        if command not in ("offer", "answer", "delete"):
            continue
        call = data["call-id"]
        reply = replies.get(cookie)
        if (call not in rows or command in mutations[call] or reply is None or request.ambiguous
                or reply.ambiguous or request.stamp >= reply.stamp):
            raise ValueError("Transação NG ambígua ou incompleta no PCAP")
        result = decode(reply.payload)
        if result.get("result") != "ok" or "warning" in result:
            raise ValueError("Transação NG falhou")
        if command != "delete":
            offer = command == "offer"
            source, dest = ("uac", "uas") if offer else ("uas", "uac")
            src, dst = rows[call][source], rows[call][dest]
            src_port, _, source_key = relay_sdp(data["sdp"], secure[src["ip"]], host=src["ip"], offer=offer)
            relay, _, destination_key = relay_sdp(result["sdp"], secure[dst["ip"]], offer=offer)
            for key in (source_key, destination_key):
                if key is not None and key_owners.setdefault(key, call) != call:
                    raise ValueError("A mesma chave SDES foi selecionada em sessões NG distintas")
            if (src_port, relay) != (src["porta"], dst["relay"]):
                raise ValueError("SDP NG divergente dos endpoints da sessão")
        mutations[call][command] = [request.stamp, reply.stamp]
    if set(mutations) != rows.keys():
        raise ValueError("Cobertura incompleta de sessões NG na captura")
    for call, stages in mutations.items():
        if set(stages) != {"offer", "answer", "delete"} or not (
                stages["offer"][1] < stages["answer"][0] and stages["answer"][1] < stages["delete"][0]):
            raise ValueError("Ciclo NG fora de ordem")
        rows[call]["indices_pacotes_ipv4_ng_base_zero"] = {cmd: [a[1], b[1]] for cmd, (a, b) in stages.items()}


def verify(capture, profile, report):
    rows = report["sessoes"]
    secure = dict(zip((UAC, UAS), PROFILES[profile]))
    sip, ports, _ = signaling(messages(capture, secure), len(rows))
    ng_lifecycle(capture, rows, secure)
    streams, expected = {}, {}
    specs = {}
    for row in rows.values():
        for name in ("uac", "uas"):
            ep = row[name]
            host = ep["ip"]
            for outgoing in (True, False):
                pair = (host, SBC) if outgoing else (SBC, host)
                key = (ep["porta"], ep["relay"]) if outgoing else (ep["relay"], ep["porta"])
                if ports[pair].get(key) != ep["call_id_sip"]:
                    raise ValueError("Diálogo SIP não corresponde à sessão NG")
                ssrc = ep["ssrc_origem"] if outgoing else ep["recepcao"]["ssrc_origem"]
                flow = pair, key
                if flow in expected:
                    raise ValueError("Portas compartilhadas por sessões distintas")
                expected[flow] = ssrc
                specs[pair] = Leg(f"{pair[0]}>{pair[1]}", 8, 160 + 10 * secure[host], "alaw", 0, not outgoing)
    direct = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y",
        f"(ip.addr == {UAC} && ip.addr == {UAS}) || (udp && udp.port == 5060)", "-T", "fields", "-e", "frame.number"])
    if direct.strip():
        raise ValueError("Tráfego de mídia direto ou SIP por UDP")
    # O meio da troca de 4 s é uma janela comum mesmo quando o estabelecimento é sequencial.
    begin, end = report["janela_midia_ns"]
    center = (begin + end) // 2
    window = center - 1_000_000_000, center + 1_000_000_000
    if window[0] < sip["plateau_start_ns"] or window[1] > sip["plateau_end_ns"]:
        raise ValueError("Janela de mídia fora dos diálogos confirmados")
    with capture.open("rb") as stream:
        for at, pair, key, seq, ts, ssrc, payload in media_packets(stream, specs, ports, ethernet=True):
            flow = pair, key
            if ssrc != expected[flow]:
                raise ValueError("SSRC trocado entre as chamadas")
            if flow not in streams:
                streams[flow] = Stream(0, 0, ssrc, FRAMES)
            streams[flow].add(seq, ts, ssrc, payload, at, window[0] <= at < window[1])
    if streams.keys() != expected.keys():
        raise ValueError("Ausência de um dos quatro fluxos nas portas anunciadas")
    summary = []
    for (pair, key), stream in streams.items():
        checked = stream.finish(window)
        if checked["seq"] != 0 or checked["timestamp"] != 0:
            raise ValueError("Origem da sequência RTP divergente")
        summary.append({"origem": pair[0], "destino": pair[1], "portas": key, "ssrc": checked["ssrc"],
                        "quadros": checked["frames"], "jitter_max_ms": checked["max_jitter_ms"]})
    return {"sip": sip, "fluxos_pcap": summary, "janela_comum_pcap_ns": window}
